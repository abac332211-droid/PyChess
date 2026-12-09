package org.pychess.educational;

import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertTrue;

import android.webkit.JavascriptInterface;
import android.webkit.WebView;

import androidx.test.core.app.ActivityScenario;
import androidx.test.ext.junit.runners.AndroidJUnit4;

import org.junit.Test;
import org.junit.runner.RunWith;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

@RunWith(AndroidJUnit4.class)
public final class MainActivitySmokeTest {
    private static final long WEB_STARTUP_TIMEOUT_SECONDS = 180;
    private static final long ENGINE_API_TIMEOUT_SECONDS = 120;
    private static final String JS_BRIDGE_NAME = "PyChessAndroidSmokeTest";

    private static final class JsResultBridge {
        private final AtomicReference<String> result;
        private final CountDownLatch completed;

        JsResultBridge(AtomicReference<String> result, CountDownLatch completed) {
            this.result = result;
            this.completed = completed;
        }

        @JavascriptInterface
        public void onResult(String json) {
            result.set(json == null ? "" : json);
            completed.countDown();
        }
    }

    private static String probeLocalHealthEndpoint() throws Exception {
        HttpURLConnection connection = (HttpURLConnection) new URL(
            "http://127.0.0.1:" + MainActivity.SERVER_PORT + "/api/health"
        ).openConnection();
        connection.setRequestMethod("GET");
        connection.setConnectTimeout(10000);
        connection.setReadTimeout(10000);
        connection.setInstanceFollowRedirects(false);
        try {
            int status = connection.getResponseCode();
            InputStream stream = status >= 400
                ? connection.getErrorStream()
                : connection.getInputStream();
            ByteArrayOutputStream body = new ByteArrayOutputStream();
            if (stream != null) {
                try (InputStream input = stream) {
                    input.transferTo(body);
                }
            }
            String response = body.toString(StandardCharsets.UTF_8);
            assertTrue(
                "Local Android HTTP health endpoint returned HTTP " + status + ": " + response,
                status == 200 && response.contains("\"ok\": true")
            );
            return response;
        } finally {
            connection.disconnect();
        }
    }

    @Test
    public void launchesArabicBoardAndRunsEmbeddedEngine() throws Exception {
        try (ActivityScenario<MainActivity> scenario = ActivityScenario.launch(MainActivity.class)) {
            AtomicReference<MainActivity> activityRef = new AtomicReference<>();
            scenario.onActivity(activityRef::set);
            MainActivity activity = activityRef.get();
            assertNotNull("Activity was not created", activity);

            long hostDeadline = System.nanoTime()
                + TimeUnit.SECONDS.toNanos(WEB_STARTUP_TIMEOUT_SECONDS);
            while (System.nanoTime() < hostDeadline && !activity.isHostStarted()) {
                if (activity.getStartupError() != null) {
                    break;
                }
                Thread.sleep(250);
            }
            String hostDiagnostics = describeActivity(activity);
            assertTrue(
                "Embedded Python HTTP host did not start within "
                    + WEB_STARTUP_TIMEOUT_SECONDS + "s (" + hostDiagnostics + ")",
                activity.isHostStarted()
            );

            String health = probeLocalHealthEndpoint();
            assertTrue("Local HTTP health response was empty", !health.isEmpty());

            long pageDeadline = System.nanoTime()
                + TimeUnit.SECONDS.toNanos(WEB_STARTUP_TIMEOUT_SECONDS);
            while (System.nanoTime() < pageDeadline && !activity.isPageLoaded()) {
                String loadError = activity.getPageLoadError();
                if (loadError != null && !activity.isRendererRecoveryInProgress()) {
                    break;
                }
                Thread.sleep(250);
            }
            String pageDiagnostics = describeActivity(activity);
            assertTrue(
                "PyChess web interface did not finish loading within "
                    + WEB_STARTUP_TIMEOUT_SECONDS + "s (" + pageDiagnostics + ")",
                activity.isPageLoaded() && activity.getPageLoadError() == null
            );
            assertTrue(
                "WebView renderer recovery was exhausted (" + pageDiagnostics + ")",
                !activity.isRendererRecoveryExhausted()
            );

            CountDownLatch completed = new CountDownLatch(1);
            AtomicReference<String> result = new AtomicReference<>("");
            JsResultBridge bridge = new JsResultBridge(result, completed);
            int pageLoadCountBeforeBridgeReload = activity.getPageLoadCount();
            activity.runOnUiThread(() -> {
                WebView currentWebView = activity.getGameWebView();
                if (currentWebView == null || activity.isRendererRecoveryExhausted()) {
                    result.set("{\"error\":\"WebView unavailable after renderer exit\"}");
                    completed.countDown();
                    return;
                }

                // addJavascriptInterface is injected into JavaScript only after a page
                // reload, so install the bridge and explicitly reload before invoking it.
                currentWebView.addJavascriptInterface(bridge, JS_BRIDGE_NAME);
                currentWebView.reload();
            });

            long bridgeReloadDeadline = System.nanoTime()
                + TimeUnit.SECONDS.toNanos(WEB_STARTUP_TIMEOUT_SECONDS);
            while (System.nanoTime() < bridgeReloadDeadline
                    && (activity.getPageLoadCount() <= pageLoadCountBeforeBridgeReload
                        || !activity.isPageLoaded())) {
                String loadError = activity.getPageLoadError();
                if (loadError != null && !activity.isRendererRecoveryInProgress()) {
                    break;
                }
                Thread.sleep(250);
            }
            assertTrue(
                "WebView did not reload after installing the JavaScript test bridge ("
                    + describeActivity(activity) + ")",
                activity.getPageLoadCount() > pageLoadCountBeforeBridgeReload
                    && activity.isPageLoaded()
                    && !activity.isRendererRecoveryExhausted()
            );

            activity.runOnUiThread(() -> {
                WebView currentWebView = activity.getGameWebView();
                if (currentWebView == null || activity.isRendererRecoveryExhausted()) {
                    result.set("{\"error\":\"WebView unavailable after renderer exit\"}");
                    completed.countDown();
                    return;
                }
                currentWebView.evaluateJavascript(
                    "(async function() {" +
                    " try {" +
                    "  const health = await fetch('/api/health').then(r => r.json());" +
                    "  const analysis = await fetch('/api/analyze', {" +
                    "   method: 'POST'," +
                    "   headers: {'Content-Type': 'application/json'}," +
                    "   body: JSON.stringify({" +
                    "    fen: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1'," +
                    "    history: [], from: 'e2', depth: 1," +
                    "    clientId: 'android-emulator-smoke', requestId: 1" +
                    "   })" +
                    "  }).then(r => r.json());" +
                    "  window." + JS_BRIDGE_NAME + ".onResult(JSON.stringify({" +
                    "   title: document.title, health: health.ok," +
                    "   legalMoveCount: analysis.legalMoveCount," +
                    "   complete: analysis.complete" +
                    "  }));" +
                    " } catch (error) {" +
                    "  window." + JS_BRIDGE_NAME + ".onResult(JSON.stringify({error: String(error)}));" +
                    " }" +
                    "})();",
                    null
                );
            });

            boolean apiCompleted = completed.await(
                ENGINE_API_TIMEOUT_SECONDS,
                TimeUnit.SECONDS
            );
            activity.runOnUiThread(() -> {
                WebView currentWebView = activity.getGameWebView();
                if (currentWebView != null) {
                    currentWebView.removeJavascriptInterface(JS_BRIDGE_NAME);
                }
            });

            assertTrue(
                "Embedded engine API did not return within "
                    + ENGINE_API_TIMEOUT_SECONDS + "s (" + describeActivity(activity) + ")",
                apiCompleted
            );

            String output = result.get();
            assertTrue("Unexpected WebView/engine response: " + output, output.contains("\"health\":true"));
            assertTrue("Expected both legal pawn moves: " + output, output.contains("\"legalMoveCount\":2"));
            assertTrue("Expected a completed engine analysis: " + output, output.contains("\"complete\":true"));
            assertTrue(
                "WebView renderer recovery was exhausted during engine API test ("
                    + describeActivity(activity) + ")",
                !activity.isRendererRecoveryExhausted()
            );
        }
    }

    private static String describeActivity(MainActivity activity) {
        return "hostStarted=" + activity.isHostStarted()
            + ", startupError=" + activity.getStartupError()
            + ", pageLoaded=" + activity.isPageLoaded()
            + ", pageLoadError=" + activity.getPageLoadError()
            + ", consoleError=" + activity.getPageConsoleError()
            + ", currentPageUrl=" + activity.getCurrentPageUrl()
            + ", pageProgress=" + activity.getPageProgress()
            + ", rendererCrashCount=" + activity.getRendererCrashCount()
            + ", rendererRecoveryAttempts=" + activity.getRendererRecoveryAttempts()
            + ", rendererRecoveryInProgress=" + activity.isRendererRecoveryInProgress()
            + ", rendererCrashError=" + activity.getRendererCrashError();
    }
}
