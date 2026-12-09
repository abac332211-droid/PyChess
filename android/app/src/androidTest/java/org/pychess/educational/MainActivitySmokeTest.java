package org.pychess.educational;

import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import android.security.NetworkSecurityPolicy;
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
    private static final long WEB_STARTUP_TIMEOUT_SECONDS = 300;
    private static final long ENGINE_API_TIMEOUT_SECONDS = 180;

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
        ActivityScenario<MainActivity> scenario = ActivityScenario.launch(MainActivity.class);
        AtomicReference<WebView> retainedWebView = new AtomicReference<>();
        try {
            long deadline = System.nanoTime()
                + TimeUnit.SECONDS.toNanos(WEB_STARTUP_TIMEOUT_SECONDS);
            AtomicReference<Boolean> hostStarted = new AtomicReference<>(false);
            AtomicReference<String> startupError = new AtomicReference<>(null);
            AtomicReference<Boolean> loaded = new AtomicReference<>(false);
            AtomicReference<String> pageLoadError = new AtomicReference<>(null);
            AtomicReference<String> diagnostics =
                new AtomicReference<>("Activity has not yet been inspected");

            AtomicReference<MainActivity> activityRef = new AtomicReference<>();
            scenario.onActivity(activity -> {
                activityRef.set(activity);
                retainedWebView.set(activity.getGameWebView());
            });
            MainActivity activity = activityRef.get();
            assertNotNull("Activity was not created", activity);

            NetworkSecurityPolicy networkPolicy = NetworkSecurityPolicy.getInstance();
            assertTrue(
                "HTTP must remain permitted for the embedded loopback service",
                networkPolicy.isCleartextTrafficPermitted("127.0.0.1")
            );
            assertTrue(
                "HTTP must remain permitted for the localhost alias",
                networkPolicy.isCleartextTrafficPermitted("localhost")
            );
            assertFalse(
                "Cleartext HTTP must be denied for external hosts",
                networkPolicy.isCleartextTrafficPermitted("example.com")
            );

            while (System.nanoTime() < deadline && !activity.isHostStarted()) {
                startupError.set(activity.getStartupError());
                diagnostics.set(describeActivity(activity));
                if (startupError.get() != null) {
                    break;
                }
                Thread.sleep(250);
            }
            hostStarted.set(activity.isHostStarted());
            diagnostics.set(describeActivity(activity));
            assertTrue(
                "Embedded Python HTTP host did not start within "
                    + WEB_STARTUP_TIMEOUT_SECONDS + "s (" + diagnostics.get() + ")",
                hostStarted.get()
            );

            String health = probeLocalHealthEndpoint();
            assertTrue("Local HTTP health response was empty", !health.isEmpty());

            while (System.nanoTime() < deadline && !activity.isPageLoaded()) {
                pageLoadError.set(activity.getPageLoadError());
                diagnostics.set(describeActivity(activity));
                if (pageLoadError.get() != null) {
                    break;
                }
                Thread.sleep(250);
            }
            pageLoadError.set(activity.getPageLoadError());
            loaded.set(activity.isPageLoaded() && pageLoadError.get() == null);
            diagnostics.set(describeActivity(activity)
                + ", progress=" + activity.getPageProgress());
            assertTrue(
                "PyChess web interface did not finish loading within "
                    + WEB_STARTUP_TIMEOUT_SECONDS + "s (" + diagnostics.get() + ")",
                loaded.get()
            );

            CountDownLatch completed = new CountDownLatch(1);
            AtomicReference<String> result = new AtomicReference<>("");
            activity.runOnUiThread(() -> {
                WebView webView = activity.getGameWebView();
                if (webView == null) {
                    result.set("webView=null");
                    completed.countDown();
                    return;
                }
                webView.evaluateJavascript(
                    "(async () => {" +
                    " const health = await fetch('/api/health').then(r => r.json());" +
                    " const analysis = await fetch('/api/analyze', {" +
                    "   method: 'POST'," +
                    "   headers: {'Content-Type': 'application/json'}," +
                    "   body: JSON.stringify({" +
                    "     fen: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1'," +
                    "     history: [], from: 'e2', depth: 1," +
                    "     clientId: 'android-emulator-smoke', requestId: 1" +
                    "   })" +
                    " }).then(r => r.json());" +
                    " return {title: document.title, health: health.ok," +
                    "         legalMoveCount: analysis.legalMoveCount," +
                    "         complete: analysis.complete};" +
                    "})()",
                    value -> {
                        result.set(value == null ? "" : value);
                        completed.countDown();
                    }
                );
            });

            assertTrue(
                "Embedded engine API did not return within "
                    + ENGINE_API_TIMEOUT_SECONDS + "s",
                completed.await(ENGINE_API_TIMEOUT_SECONDS, TimeUnit.SECONDS)
            );
            String output = result.get();
            assertTrue("Unexpected WebView/engine response: " + output, output.contains("\"health\":true"));
            assertTrue("Expected both legal pawn moves: " + output, output.contains("\"legalMoveCount\":2"));
            assertTrue("Expected a completed engine analysis: " + output, output.contains("\"complete\":true"));
        } finally {
            scenario.close();
        }

        assertNotNull("Activity did not create its initial WebView", retainedWebView.get());
        assertNull(
            "WebView must be detached from its parent before Activity teardown completes",
            retainedWebView.get().getParent()
        );
    }

    private static String describeActivity(MainActivity activity) {
        return "hostStarted=" + activity.isHostStarted()
            + ", startupError=" + activity.getStartupError()
            + ", pageLoaded=" + activity.isPageLoaded()
            + ", pageLoadError=" + activity.getPageLoadError()
            + ", consoleError=" + activity.getPageConsoleError()
            + ", currentPageUrl=" + activity.getCurrentPageUrl()
            + ", rendererRestarts=" + activity.getRendererRestartCount();
    }
}
