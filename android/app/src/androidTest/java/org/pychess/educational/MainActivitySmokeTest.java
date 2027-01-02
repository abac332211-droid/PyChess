package org.pychess.educational;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNotSame;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import android.app.Activity;
import android.app.Application;
import android.content.res.AssetManager;
import android.os.Build;
import android.os.Bundle;
import android.security.NetworkSecurityPolicy;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.TextView;
import android.webkit.WebView;
import android.webkit.WebViewRenderProcess;

import androidx.lifecycle.Lifecycle;
import androidx.test.core.app.ActivityScenario;
import androidx.test.ext.junit.runners.AndroidJUnit4;

import com.chaquo.python.Python;

import org.junit.Test;
import org.junit.runner.RunWith;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.InputStream;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.URL;
import java.security.MessageDigest;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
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

    private static String probeLocalHealthEndpoint(String baseUrl, String sessionToken) throws Exception {
        HttpURLConnection connection = (HttpURLConnection) new URL(
            baseUrl + "api/health"
        ).openConnection();
        connection.setRequestMethod("GET");
        connection.setConnectTimeout(10000);
        connection.setReadTimeout(10000);
        connection.setInstanceFollowRedirects(false);
        if (sessionToken != null) {
            connection.setRequestProperty("X-PyChess-Token", sessionToken);
        }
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
            int expectedStatus = sessionToken == null ? 403 : 200;
            assertTrue(
                "Local Android HTTP health endpoint returned HTTP " + status + ": " + response,
                status == expectedStatus
                    && (sessionToken == null || response.contains("\"ok\": true"))
            );
            return response;
        } finally {
            connection.disconnect();
        }
    }

    private static String hostBaseUrl(MainActivity activity) throws Exception {
        Field field = MainActivity.class.getDeclaredField("appUrl");
        field.setAccessible(true);
        String value = (String) field.get(activity);
        assertNotNull("Android host URL was not initialized", value);
        assertTrue("Android host URL is empty", !value.isEmpty());
        return value;
    }

    private static File hostWebRoot(MainActivity activity) throws Exception {
        Field field = MainActivity.class.getDeclaredField("webRoot");
        field.setAccessible(true);
        File value = (File) field.get(activity);
        assertNotNull("Versioned Android web asset root was not assigned", value);
        return value;
    }

    private static String hostSessionToken() throws Exception {
        String token = hostSessionTokenOrNull();
        assertNotNull("Android host session token was not initialized", token);
        return token;
    }

    private static String hostSessionTokenOrNull() throws Exception {
        Method accessor = MainActivity.class.getDeclaredMethod("currentHostSessionToken");
        accessor.setAccessible(true);
        return (String) accessor.invoke(null);
    }

    @Test
    public void launchesArabicBoardAndRunsEmbeddedEngine() throws Exception {
        // Hold the historical fixed port while the app starts. The embedded host
        // must bind to a fresh OS-assigned loopback port rather than fail startup.
        ServerSocket legacyPortReservation = new ServerSocket();
        legacyPortReservation.setReuseAddress(false);
        try {
            legacyPortReservation.bind(
                new java.net.InetSocketAddress(InetAddress.getByName("127.0.0.1"), 18765)
            );
        } catch (java.net.BindException alreadyOccupied) {
            // If another process already owns the legacy port, the intended
            // collision precondition is already satisfied.
            legacyPortReservation.close();
            legacyPortReservation = null;
        }
        ActivityScenario<MainActivity> scenario;
        try {
            scenario = ActivityScenario.launch(MainActivity.class);
        } catch (Exception | Error launchFailure) {
            if (legacyPortReservation != null) legacyPortReservation.close();
            throw launchFailure;
        }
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

            final String appUrl = hostBaseUrl(activity);
            int actualPort = android.net.Uri.parse(appUrl).getPort();
            assertTrue("The dynamically assigned host port must be valid and must not be the occupied legacy port",
                actualPort > 0 && actualPort <= 65535 && actualPort != 18765);

            String deniedHealth = probeLocalHealthEndpoint(appUrl, null);
            assertTrue("Unauthenticated local health probe should be denied",
                deniedHealth.contains("session token"));
            String health = probeLocalHealthEndpoint(appUrl, hostSessionToken());
            assertTrue("Authenticated local HTTP health response was empty", !health.isEmpty());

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

            final String failedUrl = appUrl + "__missing_main_frame_smoke__";

            // A main-frame HTTP error may be followed by onPageFinished on some
            // WebView versions. The failure UI must remain visible until navigation
            // to a different URL starts, then the normal app page must recover.
            scenario.onActivity(currentActivity -> currentActivity.getGameWebView().loadUrl(
                failedUrl
            ));
            AtomicReference<Boolean> mainFrameFailureVisible = new AtomicReference<>(false);
            long failureDeadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(30);
            while (System.nanoTime() < failureDeadline
                    && !Boolean.TRUE.equals(mainFrameFailureVisible.get())) {
                scenario.onActivity(currentActivity -> {
                    WebView failedView = currentActivity.getGameWebView();
                    String failure = currentActivity.getPageLoadError();
                    mainFrameFailureVisible.set(
                        failure != null
                        && failure.contains("HTTP 404")
                        && failedView != null
                        && failedView.getVisibility() == View.GONE
                        && hasVisibleFailureMessage(currentActivity.getWindow().getDecorView())
                    );
                });
                if (!Boolean.TRUE.equals(mainFrameFailureVisible.get())) Thread.sleep(250);
            }
            // Allow any delayed onPageFinished callback to arrive before
            // asserting the failure state is still visible.
            Thread.sleep(500);
            scenario.onActivity(currentActivity -> {
                WebView failedView = currentActivity.getGameWebView();
                String failure = currentActivity.getPageLoadError();
                mainFrameFailureVisible.set(
                    failure != null
                    && failure.contains("HTTP 404")
                    && failedView != null
                    && failedView.getVisibility() == View.GONE
                    && hasVisibleFailureMessage(currentActivity.getWindow().getDecorView())
                );
            });
            assertTrue(
                "Main-frame HTTP 404 was hidden or cleared by a late page-finished callback",
                Boolean.TRUE.equals(mainFrameFailureVisible.get())
            );

            scenario.onActivity(currentActivity -> {
                WebView failedView = currentActivity.getGameWebView();
                assertNotNull("WebView instance was lost after a recoverable HTTP failure", failedView);
                failedView.setVisibility(View.VISIBLE);
                failedView.loadUrl(appUrl);
            });
            AtomicReference<Boolean> pageRestored = new AtomicReference<>(false);
            long restoreDeadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(60);
            while (System.nanoTime() < restoreDeadline && !Boolean.TRUE.equals(pageRestored.get())) {
                scenario.onActivity(currentActivity -> pageRestored.set(
                    currentActivity.isPageLoaded()
                    && currentActivity.getPageLoadError() == null
                    && appUrl.equals(currentActivity.getCurrentPageUrl())
                ));
                if (!Boolean.TRUE.equals(pageRestored.get())) Thread.sleep(250);
            }
            assertTrue("The Arabic app page did not recover after the main-frame HTTP error",
                Boolean.TRUE.equals(pageRestored.get()));

            // Deterministically simulate a late finish from the previous 404
            // after a different main-frame navigation has already started.
            // The stale callback must not overwrite the new URL or mark it loaded.
            scenario.onActivity(currentActivity -> {
                WebView activeView = currentActivity.getGameWebView();
                invokeMainFrameCallback(currentActivity, "handleMainFramePageStarted",
                    activeView, appUrl);
                invokeMainFrameCallback(currentActivity, "handleMainFramePageFinished",
                    activeView, failedUrl);
                assertFalse("A stale page-finished callback marked the new page loaded",
                    currentActivity.isPageLoaded());
                assertEquals("A stale callback overwrote the current navigation URL",
                    appUrl, currentActivity.getCurrentPageUrl());
                assertNull("A stale callback changed the new navigation's error state",
                    currentActivity.getPageLoadError());
                invokeMainFrameCallback(currentActivity, "handleMainFramePageFinished",
                    activeView, appUrl);
            });
            AtomicReference<Boolean> manuallyAuthenticatedPageLoaded = new AtomicReference<>(false);
            long manualReadyDeadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(10);
            while (System.nanoTime() < manualReadyDeadline
                    && !Boolean.TRUE.equals(manuallyAuthenticatedPageLoaded.get())) {
                scenario.onActivity(currentActivity -> manuallyAuthenticatedPageLoaded.set(
                    currentActivity.isPageLoaded()
                    && currentActivity.getPageLoadError() == null
                ));
                if (!Boolean.TRUE.equals(manuallyAuthenticatedPageLoaded.get())) Thread.sleep(100);
            }
            assertTrue(
                "The current page-finished callback was not accepted after token injection",
                Boolean.TRUE.equals(manuallyAuthenticatedPageLoaded.get())
            );
            scenario.onActivity(currentActivity -> retainedWebView.set(currentActivity.getGameWebView()));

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
                    " const health = await window.__pyChessAuthenticatedFetch('/api/health').then(r => r.json());" +
                    " const fen = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';" +
                    " const analysisResponse = await window.__pyChessAuthenticatedFetch('/api/analyze', {" +
                    "   method: 'POST'," +
                    "   headers: {'Content-Type': 'application/json'}," +
                    "   body: JSON.stringify({fen, history: [], from: 'e2', depth: 8," +
                    "     clientId: 'android-emulator-smoke', requestId: 1})" +
                    " });" +
                    " const analysis = await analysisResponse.json();" +
                    " const legalResponse = await window.__pyChessAuthenticatedFetch('/api/legal', {" +
                    "   method: 'POST'," +
                    "   headers: {'Content-Type': 'application/json'}," +
                    "   body: JSON.stringify({fen, from: 'e2'})" +
                    " });" +
                    " const legal = await legalResponse.json();" +
                    " const bestMoveResponse = await window.__pyChessAuthenticatedFetch('/api/best-move', {" +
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
            // Reset starts a new server-side game asynchronously. Poll the
            // real UI until the server has confirmed that session and the
            // guarded best-move button becomes enabled; never bypass the guard.
            AtomicReference<String> uiClickResult = new AtomicReference<>("");
            long uiClickDeadline = System.nanoTime()
                + TimeUnit.SECONDS.toNanos(UI_CLICK_TIMEOUT_SECONDS);
            while (System.nanoTime() < uiClickDeadline && uiClickResult.get().isEmpty()) {
                CountDownLatch uiProbeCompleted = new CountDownLatch(1);
                activity.runOnUiThread(() -> {
                    WebView activeView = activity.getGameWebView();
                    if (activeView == null) {
                        uiClickResult.set("webView=null");
                        uiProbeCompleted.countDown();
                        return;
                    }
                    activeView.evaluateJavascript(
                        "(() => {" +
                        " const reset = document.getElementById('reset-board');" +
                        " if (!reset) return 'reset-unavailable';" +
                        " if (!window.__PYCHESS_ANDROID_RESET_REQUESTED__) {" +
                        "   window.__PYCHESS_ANDROID_RESET_REQUESTED__ = true;" +
                        "   reset.click();" +
                        " }" +
                        " const button = document.getElementById('best-move-button');" +
                        " if (!button) return 'button-unavailable';" +
                        " if (button.disabled) return 'waiting-for-game-session';" +
                        " const depth = document.getElementById('depth');" +
                        " if (!depth) return 'depth-unavailable';" +
                        " depth.value = '8';" +
                        " if (depth.value !== '8') return 'depth-option-unavailable';" +
                        " depth.dispatchEvent(new Event('change', {bubbles:true}));" +
                        " const depthEightSelectable = depth.value === '8';" +
                        " depth.value = '3';" +
                        " if (depth.value !== '3') return 'default-depth-unavailable';" +
                        " depth.dispatchEvent(new Event('change', {bubbles:true}));" +
                        " button.click();" +
                        " return depthEightSelectable ? 'clicked:depth8-selectable:search3' : 'depth8-not-selectable';" +
                        "})()",
                        value -> {
                            String probeResult = value == null ? "" : value;
                            if (!probeResult.contains("waiting-for-game-session")) {
                                uiClickResult.set(probeResult);
                            }
                            uiProbeCompleted.countDown();
                        }
                    );
                });
                awaitWebViewCallback(
                    uiProbeCompleted, "verified new-game readiness and best-move click",
                    activity, uiClickDeadline
                );
                if (uiClickResult.get().isEmpty()) Thread.sleep(100);
            }
            if (uiClickResult.get().isEmpty()) {
                uiClickResult.set("timed out waiting for server-confirmed new game");
            }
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

            // Exercise a real transient failure and recovery at the exact same
            // APP_URL. Stop and restart only the embedded loopback host; the
            // Android retry must replace the WebView instead of interpreting
            // ambiguous same-instance callbacks as separate navigation attempts.
            WebView failedRetryView = getActiveWebView(scenario);
            assertNotNull("Active WebView was lost before same-URL retry", failedRetryView);
            stopEmbeddedHostForRetry();
            scenario.onActivity(currentActivity -> {
                WebView currentView = currentActivity.getGameWebView();
                assertNotNull("WebView was lost while the local host was stopped", currentView);
                currentView.clearCache(true);
                currentView.loadUrl(appUrl);
            });

            AtomicReference<Boolean> sameUrlFailureVisible = new AtomicReference<>(false);
            long sameUrlFailureDeadline = System.nanoTime()
                + TimeUnit.SECONDS.toNanos(30);
            while (System.nanoTime() < sameUrlFailureDeadline
                    && !Boolean.TRUE.equals(sameUrlFailureVisible.get())) {
                scenario.onActivity(currentActivity -> {
                    WebView currentView = currentActivity.getGameWebView();
                    Button retry = findRetryButton(currentActivity.getWindow().getDecorView());
                    sameUrlFailureVisible.set(
                        currentActivity.getPageLoadError() != null
                        && appUrl.equals(currentActivity.getCurrentPageUrl())
                        && currentView != null
                        && currentView.getVisibility() == View.GONE
                        && retry != null
                        && retry.getVisibility() == View.VISIBLE
                        && hasVisibleFailureMessage(currentActivity.getWindow().getDecorView())
                    );
                });
                if (!Boolean.TRUE.equals(sameUrlFailureVisible.get())) Thread.sleep(250);
            }
            assertTrue(
                "Stopping the embedded host did not produce a visible main-frame failure at APP_URL",
                Boolean.TRUE.equals(sameUrlFailureVisible.get())
            );

            startEmbeddedHostForRetry(activity);
            String restartedDeniedHealth = probeLocalHealthEndpoint(appUrl, null);
            assertTrue("Restarted host should still reject unauthenticated health probes",
                restartedDeniedHealth.contains("session token"));
            String restartedHealth = probeLocalHealthEndpoint(appUrl, hostSessionToken());
            assertTrue("Embedded host did not become healthy after restart",
                restartedHealth.contains("\"ok\": true"));

            scenario.onActivity(currentActivity -> {
                Button retry = findRetryButton(currentActivity.getWindow().getDecorView());
                assertNotNull("Visible WebView failure did not offer a retry control", retry);
                assertEquals("Retry control should be visible before retry",
                    View.VISIBLE, retry.getVisibility());
                retry.performClick();

                WebView replacementView = currentActivity.getGameWebView();
                assertNotNull("Same-URL retry did not create a replacement WebView", replacementView);
                assertNotSame("Same-URL retry reused the failed WebView",
                    failedRetryView, replacementView);

                // Inject the old attempt's finish for the exact same URL before
                // the replacement's posted load can complete. It must be ignored
                // by WebView identity, not by URL heuristics or a nonexistent ID.
                invokeMainFrameCallback(
                    currentActivity, "handleMainFramePageFinished", failedRetryView, appUrl
                );
                assertFalse(
                    "A late finish from the failed WebView marked the replacement page loaded",
                    currentActivity.isPageLoaded()
                );
                assertNull(
                    "A late finish from the failed WebView changed replacement error state",
                    currentActivity.getPageLoadError()
                );
            });

            AtomicReference<Boolean> sameUrlRecovered = new AtomicReference<>(false);
            long sameUrlRecoveryDeadline = System.nanoTime()
                + TimeUnit.SECONDS.toNanos(120);
            while (System.nanoTime() < sameUrlRecoveryDeadline
                    && !Boolean.TRUE.equals(sameUrlRecovered.get())) {
                scenario.onActivity(currentActivity -> {
                    WebView currentView = currentActivity.getGameWebView();
                    Button retry = findRetryButton(currentActivity.getWindow().getDecorView());
                    sameUrlRecovered.set(
                        currentView != null
                        && currentView != failedRetryView
                        && currentActivity.isPageLoaded()
                        && currentActivity.getPageLoadError() == null
                        && appUrl.equals(currentActivity.getCurrentPageUrl())
                        && currentView.getVisibility() == View.VISIBLE
                        && (retry == null || retry.getVisibility() == View.GONE)
                    );
                });
                if (!Boolean.TRUE.equals(sameUrlRecovered.get())) Thread.sleep(250);
            }
            assertTrue(
                "A fresh WebView did not successfully reload the exact same APP_URL",
                Boolean.TRUE.equals(sameUrlRecovered.get())
            );
            scenario.onActivity(currentActivity ->
                retainedWebView.set(currentActivity.getGameWebView())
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

            // Seed a failure for the active APP_URL before renderer death.
            // The replacement WebView must not inherit this old instance's
            // failed-URL fence, otherwise its successful APP_URL load is rejected.
            scenario.onActivity(currentActivity -> {
                WebView activeView = currentActivity.getGameWebView();
                assertNotNull("Active WebView was lost before renderer recovery", activeView);
                invokeMainFrameError(
                    currentActivity,
                    activeView,
                    appUrl,
                    "WebView main-frame HTTP 503 renderer-recovery-smoke"
                );
                assertFalse("Injected main-frame failure unexpectedly left the page loaded",
                    currentActivity.isPageLoaded());
                assertTrue("Injected main-frame failure was not recorded",
                    currentActivity.getPageLoadError() != null
                        && currentActivity.getPageLoadError().contains("renderer-recovery-smoke"));
                assertEquals("Failed WebView should be hidden before renderer replacement",
                    View.GONE, activeView.getVisibility());
            });

            AtomicReference<Boolean> rendererOverlayVisibleAbove =
                new AtomicReference<>(false);
            AtomicReference<String> rendererOverlayState =
                new AtomicReference<>("replacement not observed");
            CountDownLatch rendererOverlayChecked = new CountDownLatch(1);
            scenario.onActivity(currentActivity -> watchRendererRestartOverlay(
                currentActivity,
                firstWebView,
                rendererOverlayVisibleAbove,
                rendererOverlayState,
                rendererOverlayChecked
            ));

            assertTrue("Could not terminate the first WebView renderer",
                terminateActiveRenderer(scenario));
            assertTrue(
                "Renderer replacement was not observed by the overlay probe: "
                    + rendererOverlayState.get(),
                rendererOverlayChecked.await(30, TimeUnit.SECONDS)
            );
            assertTrue(
                "Renderer restart feedback must remain visible above the replacement WebView: "
                    + rendererOverlayState.get(),
                Boolean.TRUE.equals(rendererOverlayVisibleAbove.get())
            );
            // This wait starts before onRenderProcessGone is delivered and includes
            // emulator scheduling latency. The app keeps its independent 60s
            // recovery timeout, which starts only after the replacement is attached.
            boolean replacementRecovered = awaitRendererRecovery(
                scenario, firstWebView, 120, TimeUnit.SECONDS
            );
            AtomicReference<String> recoveryState =
                new AtomicReference<>("Activity state unavailable");
            scenario.onActivity(currentActivity ->
                recoveryState.set(describeActivity(currentActivity))
            );
            assertTrue(
                "Replacement WebView did not load after renderer termination ("
                    + recoveryState.get() + ")",
                replacementRecovered
            );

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
            if (legacyPortReservation != null) legacyPortReservation.close();
        }

        assertNotNull("Activity did not create its initial WebView", retainedWebView.get());
        assertNull(
            "WebView must be detached from its parent before Activity teardown completes",
            retainedWebView.get().getParent()
        );
    }


    @Test
    public void versionedAssetsRemainCompleteDuringActivityRecreation() throws Exception {
        ActivityScenario<MainActivity> scenario = ActivityScenario.launch(MainActivity.class);
        ExecutorService readers = Executors.newFixedThreadPool(2);
        Application registeredApplication = null;
        Application.ActivityLifecycleCallbacks registeredCallbacks = null;
        try {
            long startupDeadline = System.nanoTime()
                    + TimeUnit.SECONDS.toNanos(WEB_STARTUP_TIMEOUT_SECONDS);
            AtomicReference<MainActivity> initialActivity = new AtomicReference<>();
            boolean ready = false;
            while (System.nanoTime() < startupDeadline && !ready) {
                scenario.onActivity(activity -> initialActivity.set(activity));
                MainActivity activity = initialActivity.get();
                assertNotNull("Activity was not created for the asset lifecycle test", activity);
                if (activity.getStartupError() != null) {
                    throw new AssertionError("Asset lifecycle test startup failed: "
                            + activity.getStartupError());
                }
                ready = activity.isHostStarted() && activity.isPageLoaded();
                if (!ready) Thread.sleep(250);
            }
            assertTrue("Android host/page did not become ready for asset lifecycle test", ready);

            final MainActivity before = initialActivity.get();
            final String beforeUrl = hostBaseUrl(before);
            final File beforeRoot = hostWebRoot(before).getCanonicalFile();
            final String tokenBefore = hostSessionToken();
            final AssetManager assets = before.getAssets();
            final String expectedIndex = sha256Asset(assets, "www/index.html");
            final String expectedApp = sha256Asset(assets, "www/app.js");
            final String expectedStyle = sha256Asset(assets, "www/style.css");

            assertTrue("Asset root must be a content-addressed published directory",
                    beforeRoot.getName().matches("pychess-web-[0-9a-f]{64}"));
            assertTrue("Published asset root is missing index.html",
                    new File(beforeRoot, "index.html").isFile());
            assertTrue("Published asset root is missing app.js",
                    new File(beforeRoot, "app.js").isFile());
            assertTrue("Published asset root is missing style.css",
                    new File(beforeRoot, "style.css").isFile());

            final CountDownLatch oldActivityDestroyed = new CountDownLatch(1);
            final CountDownLatch firstAssetResponsesCompleted = new CountDownLatch(2);
            final CountDownLatch replacementActivityCreated = new CountDownLatch(1);
            final CountDownLatch readersReady = new CountDownLatch(2);
            final CountDownLatch startReaders = new CountDownLatch(1);
            final AtomicReference<Throwable> lifecycleCallbackFailure = new AtomicReference<>();
            Application application = before.getApplication();
            Application.ActivityLifecycleCallbacks callbacks =
                    new Application.ActivityLifecycleCallbacks() {
                @Override
                public void onActivityCreated(Activity activity, Bundle state) {
                    if (activity instanceof MainActivity
                            && activity != before
                            && oldActivityDestroyed.getCount() == 0) {
                        replacementActivityCreated.countDown();
                        try {
                            // MainActivity.onCreate has scheduled asset preparation
                            // on its startup executor. Hold the new Activity at the
                            // created boundary while readers fetch from the still-live
                            // host, so those reads overlap the new Activity startup.
                            if (!firstAssetResponsesCompleted.await(3, TimeUnit.SECONDS)) {
                                lifecycleCallbackFailure.set(new AssertionError(
                                        "Asset readers did not complete during replacement Activity creation"
                                ));
                            }
                        } catch (InterruptedException interrupted) {
                            Thread.currentThread().interrupt();
                            lifecycleCallbackFailure.set(interrupted);
                        }
                    }
                }

                @Override public void onActivityStarted(Activity activity) {}
                @Override public void onActivityResumed(Activity activity) {}
                @Override public void onActivityPaused(Activity activity) {}
                @Override public void onActivityStopped(Activity activity) {}
                @Override public void onActivitySaveInstanceState(Activity activity, Bundle state) {}

                @Override
                public void onActivityDestroyed(Activity activity) {
                    if (activity == before) oldActivityDestroyed.countDown();
                }
            };
            application.registerActivityLifecycleCallbacks(callbacks);
            registeredApplication = application;
            registeredCallbacks = callbacks;

            List<Future<?>> futures = new ArrayList<>();
            for (int worker = 0; worker < 2; worker++) {
                final int workerIndex = worker;
                futures.add(readers.submit(() -> {
                    readersReady.countDown();
                    assertTrue("Asset reader did not receive its start signal",
                            startReaders.await(10, TimeUnit.SECONDS));
                    assertTrue("Replacement Activity creation was not observed by asset readers",
                            replacementActivityCreated.await(30, TimeUnit.SECONDS));
                    // The server maps the homepage to "/" (not "/index.html").
                    // Keep the asset name separate from its HTTP route.
                    String[] routes = {"", "app.js", "style.css"};
                    String[] assetNames = {"index.html", "app.js", "style.css"};
                    String[] hashes = {expectedIndex, expectedApp, expectedStyle};
                    int firstIndex = workerIndex % routes.length;
                    assertAssetResponse(
                            beforeUrl + routes[firstIndex],
                            hashes[firstIndex],
                            assetNames[firstIndex]
                    );
                    firstAssetResponsesCompleted.countDown();
                    for (int iteration = 1; iteration < 80; iteration++) {
                        int index = (iteration + workerIndex) % routes.length;
                        assertAssetResponse(
                                beforeUrl + routes[index],
                                hashes[index],
                                assetNames[index]
                        );
                        Thread.sleep(15);
                    }
                    return null;
                }));
            }
            assertTrue("Asset readers did not become ready",
                    readersReady.await(10, TimeUnit.SECONDS));
            startReaders.countDown();

            scenario.recreate();
            assertNull("Lifecycle callback failed during old Activity destruction",
                    lifecycleCallbackFailure.get());
            assertTrue("Replacement Activity was not created after recreation",
                    replacementActivityCreated.await(10, TimeUnit.SECONDS));

            long pageDeadline = System.nanoTime()
                    + TimeUnit.SECONDS.toNanos(WEB_STARTUP_TIMEOUT_SECONDS);
            AtomicReference<MainActivity> recreatedActivity = new AtomicReference<>();
            boolean recreatedReady = false;
            while (System.nanoTime() < pageDeadline && !recreatedReady) {
                scenario.onActivity(activity -> recreatedActivity.set(activity));
                MainActivity activity = recreatedActivity.get();
                recreatedReady = activity != null
                        && activity.isHostStarted()
                        && activity.isPageLoaded()
                        && activity.getPageLoadError() == null;
                if (!recreatedReady) Thread.sleep(250);
            }
            assertTrue("Recreated Activity did not regain an authenticated ready page",
                    recreatedReady);

            MainActivity after = recreatedActivity.get();
            assertEquals("Activity recreation must keep the exact live loopback URL",
                    beforeUrl, hostBaseUrl(after));
            assertEquals("Same APK assets must reuse the same immutable published directory",
                    beforeRoot, hostWebRoot(after).getCanonicalFile());
            assertEquals("Activity recreation must retain the active host session token",
                    tokenBefore, hostSessionToken());
            assertTrue("Authenticated host health failed after Activity recreation",
                    probeLocalHealthEndpoint(beforeUrl, tokenBefore).contains("\"ok\": true"));

            for (Future<?> future : futures) {
                future.get(60, TimeUnit.SECONDS);
            }
        } finally {
            if (registeredApplication != null && registeredCallbacks != null) {
                registeredApplication.unregisterActivityLifecycleCallbacks(registeredCallbacks);
            }
            readers.shutdownNow();
            readers.awaitTermination(10, TimeUnit.SECONDS);
            scenario.close();
        }
    }

    @Test
    public void embeddedHostSurvivesBackgroundForegroundAndColdActivityRestart() throws Exception {
        ActivityScenario<MainActivity> first = ActivityScenario.launch(MainActivity.class);
        String firstUrl;
        String firstToken;
        WebView firstWebView = null;
        try {
            long startupDeadline = System.nanoTime()
                    + TimeUnit.SECONDS.toNanos(WEB_STARTUP_TIMEOUT_SECONDS);
            AtomicReference<MainActivity> active = new AtomicReference<>();
            boolean ready = false;
            while (System.nanoTime() < startupDeadline && !ready) {
                first.onActivity(activity -> active.set(activity));
                MainActivity activity = active.get();
                if (activity.getStartupError() != null || activity.getPageLoadError() != null) {
                    throw new AssertionError("Initial Activity startup failed: "
                            + describeActivity(activity));
                }
                ready = activity.isHostStarted() && activity.isPageLoaded();
                if (!ready) Thread.sleep(250);
            }
            assertTrue("Initial Activity did not become ready", ready);
            first.onActivity(activity -> active.set(activity));
            MainActivity beforePause = active.get();
            firstUrl = hostBaseUrl(beforePause);
            firstToken = hostSessionToken();
            firstWebView = beforePause.getGameWebView();
            assertNotNull("Initial WebView was not attached", firstWebView);

            first.moveToState(Lifecycle.State.CREATED);
            first.moveToState(Lifecycle.State.RESUMED);

            long resumeDeadline = System.nanoTime()
                    + TimeUnit.SECONDS.toNanos(30);
            boolean resumedReady = false;
            while (System.nanoTime() < resumeDeadline && !resumedReady) {
                first.onActivity(activity -> active.set(activity));
                MainActivity activity = active.get();
                resumedReady = activity.isHostStarted()
                        && activity.isPageLoaded()
                        && activity.getPageLoadError() == null
                        && activity.getGameWebView() == firstWebView;
                if (!resumedReady) Thread.sleep(200);
            }
            assertTrue("Host/WebView did not recover after background-to-foreground transition",
                    resumedReady);
            assertEquals("Backgrounding must not change the active loopback endpoint",
                    firstUrl, hostBaseUrl(active.get()));
            assertEquals("Backgrounding must not replace the host session token",
                    firstToken, hostSessionToken());
            assertTrue("Authenticated health failed after foreground transition",
                    probeLocalHealthEndpoint(firstUrl, firstToken).contains("\"ok\": true"));
        } finally {
            first.close();
        }

        long stopDeadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(30);
        while (System.nanoTime() < stopDeadline && hostSessionTokenOrNull() != null) {
            Thread.sleep(100);
        }
        assertNull("Host shutdown did not release the Activity-owned session before relaunch",
                hostSessionTokenOrNull());

        ActivityScenario<MainActivity> second = ActivityScenario.launch(MainActivity.class);
        try {
            long restartDeadline = System.nanoTime()
                    + TimeUnit.SECONDS.toNanos(WEB_STARTUP_TIMEOUT_SECONDS);
            AtomicReference<MainActivity> restarted = new AtomicReference<>();
            boolean restartedReady = false;
            while (System.nanoTime() < restartDeadline && !restartedReady) {
                second.onActivity(activity -> restarted.set(activity));
                MainActivity activity = restarted.get();
                if (activity.getStartupError() != null || activity.getPageLoadError() != null) {
                    throw new AssertionError("Reopened Activity startup failed: "
                            + describeActivity(activity));
                }
                restartedReady = activity.isHostStarted()
                        && activity.isPageLoaded();
                if (!restartedReady) Thread.sleep(250);
            }
            assertTrue("Activity did not reopen with a ready host and page", restartedReady);
            String restartedUrl = hostBaseUrl(restarted.get());
            String restartedToken = hostSessionToken();
            assertTrue("A new Activity lifetime must receive a new session token",
                    !firstToken.equals(restartedToken));
            assertTrue("Reopened host health failed",
                    probeLocalHealthEndpoint(restartedUrl, restartedToken)
                            .contains("\"ok\": true"));
        } finally {
            second.close();
        }
    }

    private static String sha256Asset(AssetManager assets, String assetPath) throws Exception {
        try (InputStream input = assets.open(assetPath)) {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            byte[] buffer = new byte[8192];
            int count;
            while ((count = input.read(buffer)) != -1) {
                digest.update(buffer, 0, count);
            }
            return toHex(digest.digest());
        }
    }

    private static String sha256(byte[] value) throws Exception {
        MessageDigest digest = MessageDigest.getInstance("SHA-256");
        return toHex(digest.digest(value));
    }

    private static String toHex(byte[] value) {
        final char[] digits = "0123456789abcdef".toCharArray();
        StringBuilder output = new StringBuilder(value.length * 2);
        for (byte item : value) {
            int unsigned = item & 0xff;
            output.append(digits[unsigned >>> 4]);
            output.append(digits[unsigned & 0x0f]);
        }
        return output.toString();
    }

    private static void assertAssetResponse(String url, String expectedSha, String assetName)
            throws Exception {
        HttpURLConnection connection = (HttpURLConnection) new URL(url).openConnection();
        connection.setRequestMethod("GET");
        connection.setConnectTimeout(10000);
        connection.setReadTimeout(10000);
        connection.setInstanceFollowRedirects(false);
        try {
            int status = connection.getResponseCode();
            assertEquals("Static asset returned an unsuccessful HTTP status: " + assetName,
                    200, status);
            int declaredLength = connection.getContentLength();
            ByteArrayOutputStream body = new ByteArrayOutputStream();
            try (InputStream input = connection.getInputStream()) {
                byte[] buffer = new byte[8192];
                int count;
                while ((count = input.read(buffer)) != -1) {
                    body.write(buffer, 0, count);
                }
            }
            byte[] received = body.toByteArray();
            if (declaredLength >= 0) {
                assertEquals("Static asset Content-Length was truncated: " + assetName,
                        declaredLength, received.length);
            }
            assertEquals("Static asset body did not match the exact APK asset: " + assetName,
                    expectedSha, sha256(received));
        } finally {
            connection.disconnect();
        }
    }

    private static void stopEmbeddedHostForRetry() {
        Python.getInstance()
            .getModule("educational_arrows.android_host")
            .callAttr("stop");
    }

    private static void startEmbeddedHostForRetry(MainActivity activity) throws Exception {
        File webRoot = hostWebRoot(activity);
        String expectedUrl = hostBaseUrl(activity);
        int previouslyAssignedPort = android.net.Uri.parse(expectedUrl).getPort();
        String localUrl = Python.getInstance()
            .getModule("educational_arrows.android_host")
            .callAttr(
                "start", webRoot.getAbsolutePath(), previouslyAssignedPort, hostSessionToken()
            )
            .toString();
        assertEquals(
            "Embedded host restart must rebind the current dynamically assigned loopback port",
            expectedUrl,
            localUrl
        );
    }

    private static Button findRetryButton(View view) {
        if (view instanceof Button) {
            CharSequence text = ((Button) view).getText();
            if (text != null && "إعادة المحاولة".contentEquals(text)) {
                return (Button) view;
            }
        }
        if (view instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) view;
            for (int index = 0; index < group.getChildCount(); index++) {
                Button found = findRetryButton(group.getChildAt(index));
                if (found != null) return found;
            }
        }
        return null;
    }

    private static void watchRendererRestartOverlay(
            MainActivity activity,
            WebView previousView,
            AtomicReference<Boolean> visibleAbove,
            AtomicReference<String> state,
            CountDownLatch checked
    ) {
        try {
            Field rootField = MainActivity.class.getDeclaredField("rootView");
            Field statusField = MainActivity.class.getDeclaredField("statusText");
            Field progressField = MainActivity.class.getDeclaredField("progressBar");
            rootField.setAccessible(true);
            statusField.setAccessible(true);
            progressField.setAccessible(true);

            ViewGroup root = (ViewGroup) rootField.get(activity);
            View status = (View) statusField.get(activity);
            View progress = (View) progressField.get(activity);
            if (root == null || status == null || progress == null) {
                state.set("root/status/progress view was missing");
                checked.countDown();
                return;
            }

            root.setOnHierarchyChangeListener(new ViewGroup.OnHierarchyChangeListener() {
                @Override
                public void onChildViewAdded(View parent, View child) {
                    if (!(child instanceof WebView) || child == previousView) return;
                    ViewGroup container = (ViewGroup) parent;
                    boolean posted = container.post(() -> {
                        try {
                            int replacementIndex = container.indexOfChild(child);
                            int statusIndex = container.indexOfChild(status);
                            int progressIndex = container.indexOfChild(progress);
                            boolean statusVisible = status.getVisibility() == View.VISIBLE;
                            boolean progressVisible = progress.getVisibility() == View.VISIBLE;
                            boolean statusClickable = status.isClickable();
                            boolean progressClickable = progress.isClickable();
                            boolean statusAbove = statusIndex > replacementIndex;
                            boolean progressAbove = progressIndex > replacementIndex;
                            boolean restartMessage = status instanceof TextView
                                    && ((TextView) status).getText().toString()
                                            .contains("جارٍ إعادة تشغيله");

                            visibleAbove.set(
                                    statusVisible
                                    && progressVisible
                                    && statusAbove
                                    && progressAbove
                                    && !statusClickable
                                    && !progressClickable
                                    && restartMessage
                            );
                            state.set(
                                    "statusVisible=" + statusVisible
                                    + ", progressVisible=" + progressVisible
                                    + ", statusAboveWebView=" + statusAbove
                                    + ", progressAboveWebView=" + progressAbove
                                    + ", statusClickable=" + statusClickable
                                    + ", progressClickable=" + progressClickable
                                    + ", restartMessage=" + restartMessage
                                    + ", childIndices=[status:" + statusIndex
                                    + ", progress:" + progressIndex
                                    + ", webView:" + replacementIndex + "]"
                            );
                        } finally {
                            container.setOnHierarchyChangeListener(null);
                            checked.countDown();
                        }
                    });
                    if (!posted) {
                        state.set("could not post renderer-overlay inspection");
                        container.setOnHierarchyChangeListener(null);
                        checked.countDown();
                    }
                }

                @Override
                public void onChildViewRemoved(View parent, View child) {
                    // Ignore removal of the failed WebView; inspect its replacement.
                }
            });
        } catch (Throwable error) {
            state.set("overlay probe setup failed: "
                    + error.getClass().getSimpleName() + ": "
                    + String.valueOf(error.getMessage()));
            checked.countDown();
        }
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
                && hasVisibleFailureMessage(activity.getWindow().getDecorView())
            ));
            if (Boolean.TRUE.equals(failed.get())) return true;
            Thread.sleep(250);
        }
        return false;
    }

    private static void invokeMainFrameError(
            MainActivity activity,
            WebView view,
            String url,
            String message
    ) {
        try {
            Method method = MainActivity.class.getDeclaredMethod(
                "handleMainFrameNavigationError",
                WebView.class, String.class, String.class
            );
            method.setAccessible(true);
            method.invoke(activity, view, url, message);
        } catch (ReflectiveOperationException error) {
            throw new AssertionError(
                "Unable to invoke WebView main-frame error handler",
                error
            );
        }
    }

    private static void invokeMainFrameCallback(
            MainActivity activity,
            String methodName,
            WebView view,
            String url
    ) {
        try {
            Method method = MainActivity.class.getDeclaredMethod(
                methodName, WebView.class, String.class
            );
            method.setAccessible(true);
            method.invoke(activity, view, url);
        } catch (ReflectiveOperationException error) {
            throw new AssertionError(
                "Unable to invoke WebView callback handler " + methodName,
                error
            );
        }
    }

    private static boolean hasVisibleFailureMessage(View view) {
        if (view instanceof TextView) {
            CharSequence text = ((TextView) view).getText();
            if (view.getVisibility() == View.VISIBLE
                    && text != null
                    && text.toString().startsWith("تعذّر تحميل واجهة الشطرنج.")) {
                return true;
            }
        }
        if (view instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) view;
            for (int index = 0; index < group.getChildCount(); index++) {
                if (hasVisibleFailureMessage(group.getChildAt(index))) return true;
            }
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
            + ", rendererRestarts=" + activity.getRendererRestartCount()
            + ", webViewAttached=" + (activity.getGameWebView() != null)
            + ", pageProgress=" + activity.getPageProgress();
    }
}
