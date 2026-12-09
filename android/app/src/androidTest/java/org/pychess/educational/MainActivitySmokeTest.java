package org.pychess.educational;

import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertTrue;

import android.webkit.WebView;

import androidx.test.core.app.ActivityScenario;
import androidx.test.ext.junit.runners.AndroidJUnit4;

import org.junit.Test;
import org.junit.runner.RunWith;

import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

@RunWith(AndroidJUnit4.class)
public final class MainActivitySmokeTest {
    @Test
    public void launchesArabicBoardAndRunsEmbeddedEngine() throws Exception {
        try (ActivityScenario<MainActivity> scenario = ActivityScenario.launch(MainActivity.class)) {
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(45);
            AtomicReference<Boolean> loaded = new AtomicReference<>(false);
            while (System.nanoTime() < deadline && !loaded.get()) {
                scenario.onActivity(activity -> loaded.set(activity.isPageLoaded()));
                Thread.sleep(250);
            }
            assertTrue("PyChess web interface did not finish loading", loaded.get());

            CountDownLatch completed = new CountDownLatch(1);
            AtomicReference<String> result = new AtomicReference<>("");
            scenario.onActivity(activity -> {
                WebView webView = activity.getGameWebView();
                assertNotNull(webView);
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

            assertTrue("Embedded engine API timed out", completed.await(45, TimeUnit.SECONDS));
            String output = result.get();
            assertTrue("Unexpected WebView/engine response: " + output, output.contains("\"health\":true"));
            assertTrue("Expected both legal pawn moves: " + output, output.contains("\"legalMoveCount\":2"));
            assertTrue("Expected a completed engine analysis: " + output, output.contains("\"complete\":true"));
        }
    }
}
