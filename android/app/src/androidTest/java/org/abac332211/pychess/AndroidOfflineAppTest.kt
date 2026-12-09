package org.abac332211.pychess

import android.os.SystemClock
import android.view.MotionEvent
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.json.JSONArray
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

@RunWith(AndroidJUnit4::class)
class AndroidOfflineAppTest {
    private fun evaluate(activity: MainActivity, expression: String): String {
        val latch = CountDownLatch(1)
        var result = "null"
        activity.runOnUiThread {
            activity.findViewById<android.webkit.WebView>(R.id.board_webview)
                .evaluateJavascript(expression) {
                result = it ?: "null"
                latch.countDown()
            }
        }
        assertTrue("WebView JavaScript evaluation timed out", latch.await(8, TimeUnit.SECONDS))
        return result
    }

    private fun await(activity: MainActivity, expression: String, timeoutMs: Long = 20_000): Boolean {
        val deadline = SystemClock.elapsedRealtime() + timeoutMs
        while (SystemClock.elapsedRealtime() < deadline) {
            if (evaluate(activity, expression) == "true") return true
            SystemClock.sleep(150)
        }
        return false
    }

    /** Inject a real Android touch sequence at the centre of a WebView DOM square. */
    private fun tapSquare(activity: MainActivity, square: String) {
        val webView = activity.findViewById<android.webkit.WebView>(R.id.board_webview)
            ?: error("PyChess WebView is not available")
        val coordinates = JSONArray(
            evaluate(
                activity,
                "(()=>{const r=document.getElementById('sq-$square').getBoundingClientRect();" +
                    "return [r.left+r.width/2,r.top+r.height/2]})()"
            )
        )
        val location = IntArray(2)
        var scale = 1.0f
        val viewInfoLatch = CountDownLatch(1)
        activity.runOnUiThread {
            webView.getLocationOnScreen(location)
            scale = webView.scale
            viewInfoLatch.countDown()
        }
        assertTrue(
            "WebView screen coordinates were not available on the UI thread",
            viewInfoLatch.await(8, TimeUnit.SECONDS)
        )
        val x = location[0] + coordinates.getDouble(0).toFloat() * scale
        val y = location[1] + coordinates.getDouble(1).toFloat() * scale
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val downTime = SystemClock.uptimeMillis()
        val down = MotionEvent.obtain(downTime, downTime, MotionEvent.ACTION_DOWN, x, y, 0)
        val up = MotionEvent.obtain(
            downTime,
            downTime + 65,
            MotionEvent.ACTION_UP,
            x,
            y,
            0
        )
        try {
            instrumentation.sendPointerSync(down)
            SystemClock.sleep(65)
            instrumentation.sendPointerSync(up)
        } finally {
            down.recycle()
            up.recycle()
        }
    }

    @Test
    fun startsPlaysAnalysesCancelsAndRestoresLocally() {
        var activity: MainActivity? = null
        val scenario = ActivityScenario.launch(MainActivity::class.java)
        try {
            scenario.onActivity { activity = it }
            val app = activity ?: error("Activity did not launch")

            assertTrue(
                "The app did not load a 64-square board from its packaged local service",
                await(
                    app,
                    "document.readyState === 'complete' && " +
                        "document.querySelectorAll('#board .square').length === 64"
                )
            )

            // Play e2-e4 against the actual Python UCI engine using Android touch events.
            evaluate(app, "document.getElementById('mode-play').click(); true")
            tapSquare(app, "e2")
            assertTrue(
                "Legal move targets were not returned by the embedded Python service",
                await(app, "document.querySelectorAll('#board .legal-dot').length > 0")
            )
            tapSquare(app, "e4")
            assertTrue(
                "The local chess engine did not answer the player's move",
                await(
                    app,
                    "document.getElementById('status').textContent.includes('رد المحرك') || " +
                        "document.getElementById('status').textContent.includes('كش مات') || " +
                        "document.getElementById('status').textContent.includes('جمود')",
                    35_000
                )
            )
            val savedFen = evaluate(
                app,
                "JSON.stringify(JSON.parse(localStorage.getItem('pychess.game.v1')).fen)"
            )
            assertTrue("The game position was not persisted", savedFen != "null" && savedFen != "undefined")

            // Reload the WebView and ensure the same-origin local game state survives.
            evaluate(app, "location.reload(); true")
            assertTrue(
                "The saved game position was not restored after reload",
                await(
                    app,
                    "document.readyState === 'complete' && " +
                        "document.querySelectorAll('#board .square').length === 64 && " +
                        "JSON.stringify(JSON.parse(localStorage.getItem('pychess.game.v1')).fen) === $savedFen"
                )
            )

            // Teaching mode must return real MultiPV candidates and visible SVG arrows.
            evaluate(app, "document.getElementById('mode-teach').click(); true")
            tapSquare(app, "g1")
            assertTrue(
                "MultiPV analysis or its arrows did not appear",
                await(
                    app,
                    "document.querySelectorAll('#move-list .move-option').length > 0 && " +
                        "document.querySelectorAll('#arrows .arrow-path').length > 0 && " +
                        "document.getElementById('busy').hidden",
                    35_000
                )
            )

            // Reset while a deeper request is pending; stale work must not repopulate the board.
            evaluate(
                app,
                "document.getElementById('depth').value = '5'; " +
                    "document.getElementById('sq-e2').click(); " +
                    "document.getElementById('reset-board').click(); true"
            )
            assertTrue(
                "Reset did not restore the initial FEN and clear analysis",
                await(
                    app,
                    "JSON.parse(localStorage.getItem('pychess.game.v1')).fen === " +
                        "'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1' && " +
                        "document.querySelectorAll('#arrows .arrow-path').length === 0 && " +
                        "document.querySelectorAll('#move-list .move-option').length === 0"
                )
            )
            SystemClock.sleep(1_500)
            assertTrue(
                "A stale search repopulated the reset position",
                evaluate(
                    app,
                    "document.querySelectorAll('#arrows .arrow-path').length === 0 && " +
                        "document.querySelectorAll('#move-list .move-option').length === 0"
                ) == "true"
            )

            // Ensure the board offers sufficiently large touch hit areas.
            assertTrue(
                "Mobile square touch target is smaller than 36 CSS px",
                evaluate(
                    app,
                    "(()=>{const r=document.getElementById('sq-e2').getBoundingClientRect();" +
                        "return Math.min(r.width,r.height)>=36})()"
                ) == "true"
            )
        } finally {
            scenario.close()
        }
    }
}
