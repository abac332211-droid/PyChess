package org.pychess.educational;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNotSame;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import android.os.Build;
import android.security.NetworkSecurityPolicy;
import android.webkit.WebView;
import android.webkit.WebViewRenderProcess;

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
                    byte[] buffer = new byte[4096];
                    int count;
                    while ((count = input.read(buffer)) != -1) {
                        body.write(buffer, 0, count);
                    }
                }
            }
            String response = new String(body.toByteArray(), StandardCharsets.UTF_8);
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
            scenario.onActivity(activity -> activityRef.set(activity));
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

            scenario.onActivity(currentActivity -> retainedWebView.set(currentActivity.getGameWebView()));
            assertNotNull("Initial WebView was not created after the embedded host became ready",
                retainedWebView.get());

            AtomicReference<String> result = new AtomicReference<>(null);
            activity.runOnUiThread(() -> {
                WebView activeWebView = activity.getGameWebView();
                if (activeWebView == null) {
                    result.set("webView=null");
                    return;
                }
                // evaluateJavascript returns the immediate JavaScript value; it
                // does not await a returned Promise. Store the eventual result
                // in the page and poll it from Java instead.
                activeWebView.evaluateJavascript(
                    "window.__PYCHESS_ANDROID_SMOKE_RESULT__ = null;" +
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
                    " const bestMove = await fetch('/api/best-move', {" +
                    "   method: 'POST'," +
                    "   headers: {'Content-Type': 'application/json'}," +
                    "   body: JSON.stringify({" +
                    "     fen: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1'," +
                    "     history: [], depth: 1," +
                    "     clientId: 'android-best-move-smoke', requestId: 1" +
                    "   })" +
                    " }).then(r => r.json());" +
                    " return {title: document.title, health: health.ok," +
                    "         legalMoveCount: analysis.legalMoveCount," +
                    "         complete: analysis.complete," +
                    "         bestMove: bestMove.uci," +
                    "         comparisonAvailable: !!(bestMove.comparison && bestMove.comparison.available)," +
                    "         comparisonMethod: bestMove.comparison ? bestMove.comparison.method : null," +
                    "         comparisonDepth: bestMove.comparison ? bestMove.comparison.depth : 0," +
                    "         bestMoveDepth: bestMove.depth};" +
                    "})().then(value => {" +
                    " window.__PYCHESS_ANDROID_SMOKE_RESULT__ = value;" +
                    "}).catch(error => {" +
                    " window.__PYCHESS_ANDROID_SMOKE_RESULT__ = {" +
                    "   error: String(error)," +
                    "   stack: error && error.stack ? String(error.stack) : null" +
                    " };" +
                    "});",
                    ignored -> { /* result is collected by the polling loop below */ }
                );
            });

            long apiDeadline = System.nanoTime()
                + TimeUnit.SECONDS.toNanos(ENGINE_API_TIMEOUT_SECONDS);
            while (System.nanoTime() < apiDeadline && result.get() == null) {
                CountDownLatch probeCompleted = new CountDownLatch(1);
                activity.runOnUiThread(() -> {
                    WebView activeWebView = activity.getGameWebView();
                    if (activeWebView == null) {
                        result.set("webView=null");
                        probeCompleted.countDown();
                        return;
                    }
                    activeWebView.evaluateJavascript(
                        "typeof window.__PYCHESS_ANDROID_SMOKE_RESULT__ === 'object'" +
                        " && window.__PYCHESS_ANDROID_SMOKE_RESULT__ !== null ? window.__PYCHESS_ANDROID_SMOKE_RESULT__ : null",
                        value -> {
                            if (value != null && !"null".equals(value)) {
                                result.set(value);
                            }
                            probeCompleted.countDown();
                        }
                    );
                });
                assertTrue(
                    "Timed out while polling the asynchronous WebView/engine result",
                    probeCompleted.await(5, TimeUnit.SECONDS)
                );
                if (result.get() == null) Thread.sleep(250);
            }
            assertTrue(
                "Embedded engine API did not return within "
                    + ENGINE_API_TIMEOUT_SECONDS + "s",
                result.get() != null
            );
            String output = result.get();
            assertTrue("Unexpected WebView/engine response: " + output, output.contains("\"health\":true"));
            assertTrue("Expected both legal pawn moves: " + output, output.contains("\"legalMoveCount\":2"));
            assertTrue("Expected a completed engine analysis: " + output, output.contains("\"complete\":true"));
            assertTrue("Expected a full-position best move: " + output, output.contains("\"bestMove\":\""));
            assertTrue("Expected a verified two-line comparison: " + output, output.contains("\"comparisonAvailable\":true"));
            assertTrue("Expected MultiPV comparison: " + output, output.contains("\"comparisonMethod\":\"MultiPV\""));
            assertTrue("Expected comparison at depth 1: " + output, output.contains("\"comparisonDepth\":1"));
            assertTrue("Expected best-move depth 1: " + output, output.contains("\"bestMoveDepth\":1"));

            // Exercise the real Arabic WebView UI, not only direct HTTP fetches.
            // No evaluateJavascript callback is requested: Android WebView 83
            // executed the script but did not reliably deliver its ValueCallback.
            // A single DOM observer reports click dispatch and rendered readiness
            // through the debug WebChromeClient bridge instead.
            AtomicReference<String> uiSetupError = new AtomicReference<>(null);
            activity.runOnUiThread(() -> {
                WebView activeView = activity.getGameWebView();
                if (activeView == null) {
                    uiSetupError.set("webView=null");
                    return;
                }
                try {
                    activeView.evaluateJavascript(
                        "(() => {" +
                        " const prefix = 'PYCHESS_ANDROID_SMOKE_PROBE:';" +
                        " const reportError = value => {" +
                        "   console.info(prefix + 'ERROR:' + value);" +
                        "   return value;" +
                        " };" +
                        " const reset = document.getElementById('reset-board');" +
                        " if (!reset) return reportError('reset-unavailable');" +
                        " reset.click();" +
                        " const depth = document.getElementById('depth');" +
                        " if (!depth) return reportError('depth-unavailable');" +
                        " depth.value = '2';" +
                        " if (depth.value !== '2') return reportError('depth-option-unavailable');" +
                        " depth.dispatchEvent(new Event('change', {bubbles:true}));" +
                        " const button = document.getElementById('best-move-button');" +
                        " if (!button || button.disabled) return reportError('button-unavailable');" +
                        " let finished = false;" +
                        " let frameScheduled = false;" +
                        " let clickStarted = false;" +
                        " let timer = null;" +
                        " const observer = new MutationObserver(() => {" +
                        "   if (finished || frameScheduled) return;" +
                        "   frameScheduled = true;" +
                        "   requestAnimationFrame(inspect);" +
                        " });" +
                        " const snapshot = () => {" +
                        "   const panel = document.getElementById('best-move-result');" +
                        "   const status = document.getElementById('status');" +
                        "   const currentButton = document.getElementById('best-move-button');" +
                        "   return JSON.stringify({" +
                        "     panelText: panel ? String(panel.innerText || '').slice(0, 500) : 'missing-panel'," +
                        "     statusText: status ? String(status.innerText || '').slice(0, 300) : 'missing-status'," +
                        "     buttonDisabled: currentButton ? currentButton.disabled : null," +
                        "     readyState: document.readyState" +
                        "   });" +
                        " };" +
                        " const finish = (state, detail) => {" +
                        "   if (finished || !clickStarted) return;" +
                        "   finished = true;" +
                        "   observer.disconnect();" +
                        "   if (timer !== null) clearTimeout(timer);" +
                        "   console.info(prefix + state + ':' + detail);" +
                        " };" +
                        " function inspect() {" +
                        "   frameScheduled = false;" +
                        "   if (finished) return;" +
                        "   const panel = document.getElementById('best-move-result');" +
                        "   const selected = !!(panel && panel.querySelector('.best-move-uci'));" +
                        "   const comparison = !!(panel && panel.querySelector('.best-move-comparison'));" +
                        "   const explanation = !!(panel && panel.querySelector('.best-move-explanation'));" +
                        "   const arrow = !!document.querySelector('#best-move-layer .best-move-path');" +
                        "   const arabic = !!(panel && String(panel.innerText || '').includes('النقلة المختارة'));" +
                        "   const flags = [selected, comparison, explanation, arrow, arabic]" +
                        "     .map(value => value ? '1' : '0').join('');" +
                        "   if (flags === '11111') finish('READY', flags + ':' + snapshot());" +
                        " }" +
                        " observer.observe(document.documentElement, {" +
                        "   subtree: true, childList: true, attributes: true, characterData: true" +
                        " });" +
                        " timer = setTimeout(() => finish('TIMEOUT', snapshot()), 55000);" +
                        " console.info(prefix + 'INSTALLED:' + document.readyState);" +
                        " window.setTimeout(() => {" +
                        "   console.info(prefix + 'CLICK_ATTEMPT');" +
                        "   clickStarted = true;" +
                        "   try {" +
                        "     button.click();" +
                        "     console.info(prefix + 'CLICK_RETURNED');" +
                        "     inspect();" +
                        "   } catch (error) {" +
                        "     finish('ERROR', 'button-click:' + String(error));" +
                        "   }" +
                        " }, 0);" +
                        " return 'scheduled';" +
                        "})()",
                        null
                    );
                } catch (Throwable error) {
                    uiSetupError.set(error.getClass().getSimpleName() + ": "
                        + String.valueOf(error.getMessage()));
                }
            });

            // The DOM observer owns one 55-second timer. Java enforces a real
            // 60-second outer deadline and only polls a volatile native field.
            long uiDeadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(60);
            String probeMessage = null;
            boolean clickAttempted = false;
            boolean clickReturned = false;
            while (System.nanoTime() < uiDeadline) {
                String setupError = uiSetupError.get();
                if (setupError != null) break;
                probeMessage = activity.getAndroidSmokeProbeMessage();
                clickAttempted = activity.wasAndroidSmokeClickDispatched();
                clickReturned = activity.didAndroidSmokeClickReturn();
                if (probeMessage != null
                        && (probeMessage.startsWith("READY:")
                            || probeMessage.startsWith("TIMEOUT:")
                            || probeMessage.startsWith("ERROR:"))) {
                    break;
                }
                Thread.sleep(100);
            }
            assertNull(
                "Could not schedule the WebView UI probe: " + uiSetupError.get(),
                uiSetupError.get()
            );
            probeMessage = activity.getAndroidSmokeProbeMessage();
            clickAttempted = activity.wasAndroidSmokeClickDispatched();
            clickReturned = activity.didAndroidSmokeClickReturn();
            assertTrue(
                "Best-move button click attempt was not observed; returned="
                    + clickReturned + "; last WebView signal=" + probeMessage
                    + "; " + describeActivity(activity),
                clickAttempted
            );
            assertNotNull(
                "WebView UI observer sent no completion signal within 60s; last signal="
                    + probeMessage + "; " + describeActivity(activity),
                probeMessage
            );
            assertTrue(
                "The real Android UI did not render the move, Arabic explanation, "
                    + "MultiPV comparison, and best-move arrow: " + probeMessage,
                probeMessage.startsWith("READY:11111:")
            );

            // Exercise the actual renderer-death callback, rather than assuming
            // that the smoke-load path proves crash recovery.
            org.junit.Assume.assumeTrue(
                "WebViewRenderProcess.terminate requires Android API 29+",
                Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q
            );
            assertEquals("No renderer restart should have occurred before injection",
                0, activity.getRendererRestartCount());
            WebView firstWebView = retainedWebView.get();
            assertNotNull("Initial WebView reference was lost", firstWebView);

            assertTrue("Could not terminate the first WebView renderer",
                terminateActiveRenderer(scenario));
            assertTrue("Replacement WebView did not load after renderer termination",
                awaitRendererRecovery(scenario, firstWebView, 60, TimeUnit.SECONDS));

            WebView replacementWebView = getActiveWebView(scenario);
            assertNotNull("Renderer recovery did not install a replacement WebView",
                replacementWebView);
            assertNotSame("Renderer recovery reused the destroyed WebView",
                firstWebView, replacementWebView);
            assertNull("Failed WebView remained attached after renderer death",
                firstWebView.getParent());

            assertTrue("Could not terminate the replacement WebView renderer",
                terminateActiveRenderer(scenario));
            assertTrue("Second renderer death did not reach the bounded failure state",
                awaitRendererFailure(scenario, 30, TimeUnit.SECONDS));
            assertEquals("The app must not retry beyond its single recovery attempt",
                1, getRendererRestartCount(scenario));
        } finally {
            scenario.close();
        }

        assertNotNull("Activity did not create its initial WebView", retainedWebView.get());
        assertNull(
            "WebView must be detached from its parent before Activity teardown completes",
            retainedWebView.get().getParent()
        );
    }

    private static boolean terminateActiveRenderer(
            ActivityScenario<MainActivity> scenario
    ) {
        AtomicReference<Boolean> terminated = new AtomicReference<>(false);
        scenario.onActivity(activity -> {
            WebView view = activity.getGameWebView();
            WebViewRenderProcess renderer = view == null
                    ? null : view.getWebViewRenderProcess();
            terminated.set(renderer != null && renderer.terminate());
        });
        return Boolean.TRUE.equals(terminated.get());
    }

    private static WebView getActiveWebView(ActivityScenario<MainActivity> scenario) {
        AtomicReference<WebView> current = new AtomicReference<>();
        scenario.onActivity(activity -> current.set(activity.getGameWebView()));
        return current.get();
    }

    private static int getRendererRestartCount(ActivityScenario<MainActivity> scenario) {
        AtomicReference<Integer> count = new AtomicReference<>(-1);
        scenario.onActivity(activity -> count.set(activity.getRendererRestartCount()));
        return count.get();
    }

    private static boolean awaitRendererRecovery(
            ActivityScenario<MainActivity> scenario,
            WebView previousView,
            long timeout,
            TimeUnit unit
    ) throws InterruptedException {
        long deadline = System.nanoTime() + unit.toNanos(timeout);
        while (System.nanoTime() < deadline) {
            AtomicReference<Boolean> recovered = new AtomicReference<>(false);
            scenario.onActivity(activity -> {
                WebView current = activity.getGameWebView();
                recovered.set(
                    activity.getRendererRestartCount() == 1
                    && current != null
                    && current != previousView
                    && activity.isPageLoaded()
                    && activity.getPageLoadError() == null
                );
            });
            if (Boolean.TRUE.equals(recovered.get())) return true;
            Thread.sleep(250);
        }
        return false;
    }

    private static boolean awaitRendererFailure(
            ActivityScenario<MainActivity> scenario,
            long timeout,
            TimeUnit unit
    ) throws InterruptedException {
        long deadline = System.nanoTime() + unit.toNanos(timeout);
        while (System.nanoTime() < deadline) {
            AtomicReference<Boolean> failed = new AtomicReference<>(false);
            scenario.onActivity(activity -> failed.set(
                activity.getRendererRestartCount() == 1
                && activity.getGameWebView() == null
                && activity.getPageLoadError() != null
            ));
            if (Boolean.TRUE.equals(failed.get())) return true;
            Thread.sleep(250);
        }
        return false;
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
