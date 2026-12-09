package org.abac332211.pychess

import android.app.Activity
import android.os.Bundle
import android.view.View
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.ProgressBar
import android.widget.TextView
import com.chaquo.python.Python
import java.io.File

class MainActivity : Activity() {
    private var boardWebView: WebView? = null
    private lateinit var loadingPanel: View
    private lateinit var loading: ProgressBar
    private lateinit var loadingMessage: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        setTheme(R.style.Theme_PyChess)
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        applyWindowInsets()

        loadingPanel = findViewById(R.id.loading_panel)
        loading = findViewById(R.id.loading)
        loadingMessage = findViewById(R.id.loading_message)
        boardWebView = findViewById(R.id.board_webview)
        configureWebView()
        startLocalEngineAndServer()
    }

    private fun applyWindowInsets() {
        if (android.os.Build.VERSION.SDK_INT >= 30) {
            val root = findViewById<View>(R.id.root_container)
            root.setOnApplyWindowInsetsListener { view, insets ->
                val bars = insets.getInsets(android.view.WindowInsets.Type.systemBars())
                view.setPadding(bars.left, bars.top, bars.right, bars.bottom)
                insets
            }
        }
    }

    private fun configureWebView() {
        val view = boardWebView ?: return
        view.settings.javaScriptEnabled = true
        view.settings.domStorageEnabled = true
        view.settings.databaseEnabled = true
        view.settings.allowFileAccess = false
        view.settings.allowContentAccess = false
        view.settings.setSupportZoom(false)
        view.settings.builtInZoomControls = false
        view.settings.displayZoomControls = false
        view.settings.textZoom = 100
        view.settings.mixedContentMode = android.webkit.WebSettings.MIXED_CONTENT_NEVER_ALLOW
        view.setBackgroundColor(android.graphics.Color.rgb(242, 244, 241))
        view.isVerticalScrollBarEnabled = true
        view.isHorizontalScrollBarEnabled = false
        view.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(
                view: WebView,
                request: WebResourceRequest
            ): Boolean {
                val host = request.url.host
                return host != "127.0.0.1" && host != "localhost"
            }

            override fun onPageFinished(view: WebView, url: String) {
                loadingPanel.visibility = View.GONE
            }

            override fun onReceivedError(
                view: WebView,
                request: WebResourceRequest,
                error: android.webkit.WebResourceError
            ) {
                if (request.isForMainFrame) {
                    showStartupError("تعذر تحميل واجهة PyChess المحلية: ${error.description}")
                }
            }

            override fun onRenderProcessGone(
                view: WebView,
                detail: RenderProcessGoneDetail
            ): Boolean {
                if (view === boardWebView) {
                    (view.parent as? android.view.ViewGroup)?.removeView(view)
                    view.destroy()
                    boardWebView = null
                    runOnUiThread { recreate() }
                }
                return true
            }
        }
    }

    private fun copyWebAssets(): File {
        val target = File(filesDir, "web")
        if (!target.exists() && !target.mkdirs()) {
            throw IllegalStateException("Unable to create the local web asset directory")
        }
        val names = assets.list("web") ?: emptyArray()
        if (names.isEmpty()) {
            throw IllegalStateException("The packaged web interface is missing")
        }
        for (name in names) {
            assets.open("web/$name").use { input ->
                File(target, name).outputStream().use { output -> input.copyTo(output) }
            }
        }
        return target
    }

    private fun startLocalEngineAndServer() {
        loadingPanel.visibility = View.VISIBLE
        loading.visibility = View.VISIBLE
        loadingMessage.visibility = View.VISIBLE
        loadingMessage.text = getString(R.string.starting_engine)
        Thread({
            try {
                val webRoot = copyWebAssets()
                val module = Python.getInstance().getModule("educational_arrows.android_host")
                val port = module.callAttr("start_server", webRoot.absolutePath, 18765)
                    .toString().toInt()
                runOnUiThread {
                    val view = boardWebView
                    if (view != null && !isFinishing) {
                        view.loadUrl("http://127.0.0.1:$port/")
                    }
                }
            } catch (error: Throwable) {
                runOnUiThread {
                    showStartupError(
                        "تعذر تشغيل المحرك المحلي. أعد فتح التطبيق.\n" +
                            (error.message ?: error.javaClass.simpleName)
                    )
                }
            }
        }, "pychess-android-bootstrap").start()
    }

    private fun showStartupError(message: String) {
        loading.visibility = View.GONE
        loadingPanel.visibility = View.VISIBLE
        loadingMessage.visibility = View.VISIBLE
        loadingMessage.text = message + "\n\nاضغط هنا لإعادة المحاولة"
        loadingMessage.setOnClickListener {
            loadingMessage.setOnClickListener(null)
            startLocalEngineAndServer()
        }
    }

    override fun onPause() {
        boardWebView?.onPause()
        super.onPause()
    }

    override fun onResume() {
        super.onResume()
        boardWebView?.onResume()
        boardWebView?.resumeTimers()
    }

    override fun onStop() {
        super.onStop()
        Thread({
            try {
                Python.getInstance().getModule("educational_arrows.android_host")
                    .callAttr("pause_searches")
            } catch (_: Throwable) {
                // The process may already be shutting down.
            }
        }, "pychess-background-stop").start()
    }

    override fun onDestroy() {
        if (isFinishing && !isChangingConfigurations) {
            Thread({
                try {
                    Python.getInstance().getModule("educational_arrows.android_host")
                        .callAttr("stop_server")
                } catch (_: Throwable) {
                    // Android will reclaim the process and its loopback socket.
                }
            }, "pychess-android-shutdown").start()
        }
        boardWebView?.apply {
            stopLoading()
            loadUrl("about:blank")
            clearHistory()
            removeAllViews()
            destroy()
        }
        boardWebView = null
        super.onDestroy()
    }
}
