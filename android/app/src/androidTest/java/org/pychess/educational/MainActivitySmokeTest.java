package org.pychess.educational;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNotSame;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import android.os.Build;
import android.os.SystemClock;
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
    private static final long ENGINE_API_TIMEOUT_SECONDS = 300;
    // Hosted TCG emulators can pause the WebView renderer under CPU pressure.
    // Each logical probe uses one overall deadline; individual callbacks must
    // not introduce a shorter timeout that defeats that deadline.
    private static final long UI_CLICK_TIMEOUT_SECONDS = 30;
    private static final long UI_RENDER_TIMEOUT_SECONDS = 120;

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
                    " const fen = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';" +
                    " const analysisResponse = await fetch('/api/analyze', {" +
                    "   method: 'POST'," +
                    "   headers: {'Content-Type': 'application/json'}," +
                    "   body: JSON.stringify({fen, history: [], from: 'e2', depth: 8," +
                    "     clientId: 'android-emulator-smoke', requestId: 1})" +
                    " });" +
                    " const analysis = await analysisResponse.json();" +
                    " const legalResponse = await fetch('/api/legal', {" +
                    "   method: 'POST'," +
                    "   headers: {'Content-Type': 'application/json'}," +
                    "   body: JSON.stringify({fen, from: 'e2'})" +
                    " });" +
                    " const legal = await legalResponse.json();" +
                    " const bestMoveResponse = await fetch('/api/best-move', {" +
                    "   method: 'POST'," +
                    "   headers: {'Content-Type': 'application/json'}," +
                    "   body: JSON.stringify({fen, history: [], depth: 1," +
                    "     clientId: 'android-best-move-smoke', requestId: 1})" +
                    " });" +
                    " const bestMove = await bestMoveResponse.json();" +
                    " return {title: document.title, health: health.ok," +
                    "         analysisHttpStatus: analysisResponse.status," +
                    "         analysisOk: analysisResponse.ok," +
                    "         analysisError: analysis.error || null," +
                    "         analysisDetail: analysis.detail || null," +
                    "         analysisStale: analysis.stale === true," +
                    "         analysisPayload: analysis," +
                    "         legalHttpStatus: legalResponse.status," +
                    "         legalMoveCountFromApi: Array.isArray(legal.moves) ? legal.moves.length : null," +
                    "         legalMoveUci: Array.isArray(legal.moves) ? legal.moves.map(move => move.uci) : []," +
                    "         legalMoveCount: analysis.legalMoveCount," +
                    "         complete: analysis.complete," +
                    "         analysisDepth: analysis.depth," +
                    "         analysisRequestedDepth: analysis.requestedDepth," +
                    "         analysisDepthReached: analysis.depthReached === true," +
                    "         analysisDepthReachedConsistent: analysis.depthReached === (analysis.depth === analysis.requestedDepth)," +
                    "         analysisDepthWithinRange: Number.isInteger(analysis.depth) && analysis.depth >= 1 && analysis.depth <= 8," +
                    "         analysisDepthStatusHonest: analysis.depthReached === true || String(analysis.warning || '').includes('لم يصل البحث إلى العمق المطلوب')," +
                    "         analysisComplete: analysis.complete," +
                    "         bestMoveHttpStatus: bestMoveResponse.status," +
                    "         bestMoveError: bestMove.error || null," +
                    "         bestMoveDetail: bestMove.detail || null," +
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
                awaitWebViewCallback(
                    probeCompleted, "asynchronous WebView/engine result poll",
                    activity, apiDeadline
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
            assertTrue("Selected-piece analysis endpoint failed: " + output, output.contains("\"analysisOk\":true"));
            assertTrue("Legal endpoint did not return both e2 pawn moves: " + output, output.contains("\"legalMoveCountFromApi\":2"));
            assertTrue("Expected both legal pawn moves from analysis: " + output, output.contains("\"legalMoveCount\":2"));
            assertTrue("Expected a complete MultiPV root set at the returned depth: " + output, output.contains("\"complete\":true"));
            assertTrue("Expected the endpoint to report requested depth 8: " + output, output.contains("\"analysisRequestedDepth\":8"));
            assertTrue("Expected the completed depth to be within the supported range: " + output, output.contains("\"analysisDepthWithinRange\":true"));
            assertTrue("Expected depthReached to exactly match requested and completed depth: " + output, output.contains("\"analysisDepthReachedConsistent\":true"));
            assertTrue("Expected requested-versus-completed depth to be reported honestly: " + output, output.contains("\"analysisDepthStatusHonest\":true"));
            assertTrue("Expected selected-piece MultiPV analysis to be complete at its reported depth: " + output, output.contains("\"analysisComplete\":true"));
            assertTrue("Expected a full-position best move: " + output, output.contains("\"bestMove\":\""));
            assertTrue("Expected a verified two-line comparison: " + output, output.contains("\"comparisonAvailable\":true"));
            assertTrue("Expected MultiPV comparison: " + output, output.contains("\"comparisonMethod\":\"MultiPV\""));
            assertTrue("Expected comparison at depth 1: " + output, output.contains("\"comparisonDepth\":1"));
            assertTrue("Expected best-move depth 1: " + output, output.contains("\"bestMoveDepth\":1"));

            // Exercise the real Arabic WebView UI, not only direct HTTP fetches.
            CountDownLatch uiClickCompleted = new CountDownLatch(1);
            AtomicReference<String> uiClickResult = new AtomicReference<>("");
            activity.runOnUiThread(() -> {
                WebView activeView = activity.getGameWebView();
                if (activeView == null) {
                    uiClickResult.set("webView=null");
                    uiClickCompleted.countDown();
                    return;
                }
                activeView.evaluateJavascript(
                    "(() => {" +
                    " const reset = document.getElementById('reset-board');" +
                    " if (!reset) return 'reset-unavailable';" +
                    " reset.click();" +
                    " const depth = document.getElementById('depth');" +
                    " if (!depth) return 'depth-unavailable';" +
                    " depth.value = '8';" +
                    " if (depth.value !== '8') return 'depth-option-unavailable';" +
                    " depth.dispatchEvent(new Event('change', {bubbles:true}));" +
                    " const depthEightSelectable = depth.value === '8';" +
                    " depth.value = '3';" +
                    " if (depth.value !== '3') return 'default-depth-unavailable';" +
                    " depth.dispatchEvent(new Event('change', {bubbles:true}));" +
                    " const button = document.getElementById('best-move-button');" +
                    " if (!button || button.disabled) return 'button-unavailable';" +
                    " button.click();" +
                    " return depthEightSelectable ? 'clicked:depth8-selectable:search3' : 'depth8-not-selectable';" +
                    "})()",
                    value -> {
                        uiClickResult.set(value == null ? "" : value);
                        uiClickCompleted.countDown();
                    }
                );
            });
            long uiClickDeadline = System.nanoTime()
                + TimeUnit.SECONDS.toNanos(UI_CLICK_TIMEOUT_SECONDS);
            awaitWebViewCallback(
                uiClickCompleted, "best-move button click", activity, uiClickDeadline
            );
            assertTrue("Best-move button was unavailable: " + uiClickResult.get(),
                uiClickResult.get().contains("clicked:depth8-selectable:search3"));

            long uiDeadline = System.nanoTime()
                + TimeUnit.SECONDS.toNanos(UI_RENDER_TIMEOUT_SECONDS);
            AtomicReference<String> uiState = new AtomicReference<>("not inspected");
            while (System.nanoTime() < uiDeadline) {
                CountDownLatch uiProbeCompleted = new CountDownLatch(1);
                activity.runOnUiThread(() -> {
                    WebView activeView = activity.getGameWebView();
                    if (activeView == null) {
                        uiState.set("webView=null");
                        uiProbeCompleted.countDown();
                        return;
                    }
                    activeView.evaluateJavascript(
                        "(() => {" +
                        " const panel = document.getElementById('best-move-result');" +
                        " const selected = !!(panel && panel.querySelector('.best-move-uci'));" +
                        " const comparison = !!(panel && panel.querySelector('.best-move-comparison'));" +
                        " const explanation = !!(panel && panel.querySelector('.best-move-explanation'));" +
                        " const bestMoveUciNode = panel && panel.querySelector('.best-move-uci');" +
                        " const bestMoveUci = bestMoveUciNode ? String(bestMoveUciNode.textContent || '').trim().toLowerCase() : '';" +
                        " const validUci = /^[a-h][1-8][a-h][1-8][qrbn]?$/.test(bestMoveUci);" +
                        " const expectedDestination = validUci ? bestMoveUci.slice(2, 4) : '';" +
                        " const layer = document.getElementById('best-move-layer');" +
                        " const arrow = layer && layer.querySelector('path.best-move-arrow');" +
                        " const origin = layer && layer.querySelector('circle.best-move-origin');" +
                        " const target = layer && layer.querySelector('circle.best-move-target');" +
                        " const actualOrigin = origin ? String(origin.dataset.square || '').toLowerCase() : '';" +
                        " const actualDestination = target ? String(target.dataset.square || '').toLowerCase() : '';" +
                        " const arrowMatches = !!(arrow && validUci &&" +
                        "   String(arrow.dataset.from || '').toLowerCase() === bestMoveUci.slice(0, 2) &&" +
                        "   String(arrow.dataset.to || '').toLowerCase() === expectedDestination);" +
                        " const markersPresent = !!(origin && target &&" +
                        "   actualOrigin === bestMoveUci.slice(0, 2) && actualDestination === expectedDestination);" +
                        " const arabic = !!(panel && panel.innerText.includes('النقلة المختارة'));" +
                        " const flags = [selected, comparison, explanation, arrowMatches, markersPresent, arabic]" +
                        "   .map(value => value ? '1' : '0').join('');" +
                        " const metrics = panel ? panel.querySelectorAll('.best-move-metrics strong') : [];" +
                        " const actualDepth = metrics.length > 1 ? String(metrics[1].innerText || '').trim() : '';" +
                        " const actualDepthNumber = Number(actualDepth);" +
                        " const sourceText = panel && panel.querySelector('.best-move-source') ? String(panel.querySelector('.best-move-source').innerText || '') : '';" +
                        " const warningNode = panel ? panel.querySelector('.best-move-warning') : null;" +
                        " const targetWarning = !!(warningNode && String(warningNode.innerText || '').includes('لم يصل البحث إلى العمق المطلوب'));" +
                        " const status = document.getElementById('status');" +
                        " const button = document.getElementById('best-move-button');" +
                        " const snapshot = JSON.stringify({" +
                        "   panelText: panel ? String(panel.innerText || '').slice(0, 500) : 'missing-panel'," +
                        "   statusText: status ? String(status.innerText || '').slice(0, 300) : 'missing-status'," +
                        "   buttonDisabled: button ? button.disabled : null," +
                        "   readyState: document.readyState" +
                        " });" +
                        " const requestedDepth = sourceText.includes('عمق مطلوب 3');" +
                        " const depthStatusHonest = Number.isInteger(actualDepthNumber) && actualDepthNumber >= 1 && actualDepthNumber <= 3 && (actualDepthNumber === 3 || targetWarning);" +
                        " return flags === '111111' && requestedDepth && depthStatusHonest ? 'READY:' + flags + ':actual=' + actualDepth + ':requested=3:warning=' + targetWarning : 'PENDING:' + flags + ':actual=' + actualDepth + ':requested=' + requestedDepth + ':warning=' + targetWarning + ':' + snapshot;" +
                        "})()",
                        value -> {
                            uiState.set(value == null ? "" : value);
                            uiProbeCompleted.countDown();
                        }
                    );
                });
                awaitWebViewCallback(
                    uiProbeCompleted, "Arabic best-move UI probe", activity, uiDeadline
                );
                if (uiState.get().contains("READY:111111:actual=") && uiState.get().contains(":requested=3:warning=")) break;
                Thread.sleep(250);
            }
            assertTrue(
                "The real Android UI did not render the move, Arabic explanation, " +
                    "MultiPV comparison, directional best-move arrow with matching origin and destination markers, and honest requested/completed depth reporting: " + uiState.get(),
                uiState.get().contains("READY:111111:actual=") && uiState.get().contains(":requested=3:warning=")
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

            long rendererTerminationRequestedAt = SystemClock.elapsedRealtime();
            assertTrue("Could not terminate the first WebView renderer",
                terminateActiveRenderer(scenario));
            long rendererTerminateCallReturnedAt = SystemClock.elapsedRealtime();
            System.out.println("ANDROID_RENDERER_TEST first-terminate-requested="
                    + rendererTerminationRequestedAt
                    + " first-terminate-call-returned=" + rendererTerminateCallReturnedAt
                    + " callDurationMs=" + (rendererTerminateCallReturnedAt - rendererTerminationRequestedAt));
            AtomicReference<String> recoveryDiagnostics = new AtomicReference<>("no recovery snapshot");
            boolean recovered = awaitRendererRecovery(scenario, firstWebView, recoveryDiagnostics);
            assertTrue("Replacement WebView did not load within the Activity recovery deadline; "
                    + "terminateRequestedAt=" + rendererTerminationRequestedAt
                    + " terminateCallReturnedAt=" + rendererTerminateCallReturnedAt
                    + " diagnostics=(" + recoveryDiagnostics.get() + ")",
                recovered);

            WebView replacementWebView = getActiveWebView(scenario);
            assertNotNull("Renderer recovery did not install a replacement WebView",
                replacementWebView);
            assertNotSame("Renderer recovery reused the destroyed WebView",
                firstWebView, replacementWebView);
            assertNull("Failed WebView remained attached after renderer death",
                firstWebView.getParent());
            scenario.onActivity(recoveredActivity -> {
                assertEquals("The replacement must finish the local application URL",
                    "http://127.0.0.1:" + MainActivity.SERVER_PORT + "/",
                    recoveredActivity.getCurrentPageUrl());
                assertTrue("Replacement WebView did not report a completed local page load: "
                        + describeActivity(recoveredActivity),
                    recoveredActivity.isPageLoaded());
                assertTrue("Replacement WebView is not attached to the Activity root: "
                        + describeActivity(recoveredActivity),
                    replacementWebView.getParent() != null);
                assertTrue("Recovery completion occurred after its production deadline: "
                        + describeActivity(recoveredActivity),
                    recoveredActivity.getRendererRecoveryCompletedAtElapsedRealtime() > 0L
                    && recoveredActivity.getRendererRecoveryCompletedAtElapsedRealtime()
                        <= recoveredActivity.getRendererRecoveryDeadlineElapsedRealtime());
            });

            assertTrue("Could not terminate the replacement WebView renderer",
                terminateActiveRenderer(scenario));
            assertTrue("Second renderer death did not reach the bounded failure state ("
                    + describeScenario(scenario) + ")",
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


    private static void awaitWebViewCallback(
            CountDownLatch completed,
            String operation,
            MainActivity activity,
            long deadlineNanos
    ) throws InterruptedException {
        while (completed.getCount() != 0) {
            if (activity.getPageLoadError() != null) {
                throw new AssertionError(
                    operation + " aborted because the WebView reported a page failure ("
                        + describeActivity(activity) + ")"
                );
            }
            long remaining = deadlineNanos - System.nanoTime();
            if (remaining <= 0) break;
            completed.await(Math.min(remaining, TimeUnit.SECONDS.toNanos(1)),
                TimeUnit.NANOSECONDS);
        }
        assertTrue(
            operation + " callback did not complete before its overall deadline ("
                + describeActivity(activity) + ")",
            completed.getCount() == 0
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
            AtomicReference<String> diagnostics
    ) throws InterruptedException {
        // Follow the app-owned timer, which starts when the replacement is attached.
        // A test-only setup watchdog covers delay before the callback creates the view.
        long testWaitStartedAt = SystemClock.elapsedRealtime();
        long setupWatchdogMs = MainActivity.RENDERER_RECOVERY_TIMEOUT_MS;
        long schedulerGraceMs = 5_000L;
        while (true) {
            AtomicReference<Boolean> recovered = new AtomicReference<>(false);
            AtomicReference<Boolean> failed = new AtomicReference<>(false);
            AtomicReference<Long> rendererGoneAt = new AtomicReference<>(0L);
            AtomicReference<Long> recoveryDeadline = new AtomicReference<>(0L);
            AtomicReference<Long> now = new AtomicReference<>(0L);
            scenario.onActivity(activity -> {
                WebView current = activity.getGameWebView();
                long completedAt = activity.getRendererRecoveryCompletedAtElapsedRealtime();
                long deadlineAt = activity.getRendererRecoveryDeadlineElapsedRealtime();
                now.set(SystemClock.elapsedRealtime());
                rendererGoneAt.set(activity.getRendererGoneAtElapsedRealtime());
                recoveryDeadline.set(deadlineAt);
                recovered.set(
                    activity.getRendererRestartCount() == 1
                    && current != null && current != previousView
                    && current.getParent() != null
                    && activity.isPageLoaded()
                    && activity.getPageLoadError() == null
                    && ("http://127.0.0.1:" + MainActivity.SERVER_PORT + "/")
                        .equals(activity.getCurrentPageUrl())
                    && completedAt > 0L && deadlineAt > 0L && completedAt <= deadlineAt
                );
                failed.set(activity.isRendererRecoveryFailed()
                    || (activity.getRendererRestartCount() == 1
                        && activity.getPageLoadError() != null));
                diagnostics.set(describeActivity(activity));
            });
            if (Boolean.TRUE.equals(recovered.get())) return true;
            if (Boolean.TRUE.equals(failed.get())) return false;

            long currentTime = now.get();
            long deadlineAt = recoveryDeadline.get();
            long goneAt = rendererGoneAt.get();
            if (deadlineAt > 0L && currentTime > deadlineAt + schedulerGraceMs) {
                diagnostics.set(diagnostics.get() + " recoveryObservationExpired=true");
                return false;
            }
            if (deadlineAt == 0L && goneAt > 0L
                    && currentTime > goneAt + setupWatchdogMs) {
                diagnostics.set(diagnostics.get() + " replacementSetupWatchdogExpired=true");
                return false;
            }
            if (goneAt == 0L && currentTime > testWaitStartedAt + setupWatchdogMs) {
                diagnostics.set(diagnostics.get() + " rendererCallbackWatchdogExpired=true");
                return false;
            }
            Thread.sleep(250);
        }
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
        WebView view = activity.getGameWebView();
        return "hostStarted=" + activity.isHostStarted()
            + ", startupError=" + activity.getStartupError()
            + ", pageLoaded=" + activity.isPageLoaded()
            + ", pageLoadError=" + activity.getPageLoadError()
            + ", consoleError=" + activity.getPageConsoleError()
            + ", currentPageUrl=" + activity.getCurrentPageUrl()
            + ", rendererRestartCount=" + activity.getRendererRestartCount()
            + ", replacementExists=" + (view != null)
            + ", replacementAttachedToParent=" + (view != null && view.getParent() != null)
            + ", pageProgress=" + activity.getPageProgress()
            + ", rendererRecovery=" + activity.getRendererRecoveryDiagnostics();
    }

    private static String describeScenario(ActivityScenario<MainActivity> scenario) {
        AtomicReference<String> description = new AtomicReference<>("Activity unavailable");
        scenario.onActivity(activity -> description.set(describeActivity(activity)));
        return description.get();
    }
}
