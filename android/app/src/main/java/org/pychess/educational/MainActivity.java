package org.pychess.educational;

import android.app.Activity;
import android.graphics.Color;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.webkit.ConsoleMessage;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.ProgressBar;
import android.widget.TextView;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class MainActivity extends Activity {
    public static final int SERVER_PORT = 18765;
    private static final String APP_URL = "http://127.0.0.1:" + SERVER_PORT + "/";
    private final ExecutorService startupExecutor = Executors.newSingleThreadExecutor();

    private FrameLayout rootView;
    private WebView webView;
    private ProgressBar progressBar;
    private int rendererRestartCount = 0;
    private TextView statusText;
    private volatile boolean pageLoaded = false;
    private volatile boolean hostStarted = false;
    private volatile String startupError = null;
    private volatile String pageLoadError = null;
    private volatile String pageConsoleError = null;
    private volatile String currentPageUrl = "";
    private volatile int pageProgress = 0;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        buildLoadingView();
        startEmbeddedApplication();
    }

    private void buildLoadingView() {
        rootView = new FrameLayout(this);
        rootView.setBackgroundColor(Color.WHITE);

        webView = createConfiguredWebView();
        webView.setVisibility(View.GONE);

        progressBar = new ProgressBar(this);
        FrameLayout.LayoutParams progressParams = new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.CENTER
        );

        statusText = new TextView(this);
        statusText.setText(getString(R.string.starting_engine));
        statusText.setTextColor(Color.DKGRAY);
        statusText.setTextSize(16);
        statusText.setGravity(Gravity.CENTER);
        FrameLayout.LayoutParams statusParams = new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.CENTER_HORIZONTAL | Gravity.CENTER_VERTICAL
        );
        statusParams.topMargin = 64;

        rootView.addView(webView, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
        ));
        rootView.addView(progressBar, progressParams);
        rootView.addView(statusText, statusParams);
        setContentView(rootView);
    }

    private WebView createConfiguredWebView() {
        WebView view = new WebView(this);
        view.setId(R.id.game_web_view);
        WebSettings settings = view.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setDatabaseEnabled(false);
        view.setOverScrollMode(View.OVER_SCROLL_NEVER);
        view.setBackgroundColor(Color.WHITE);
        WebView.setWebContentsDebuggingEnabled(BuildConfig.DEBUG);
        view.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onProgressChanged(WebView currentView, int newProgress) {
                pageProgress = newProgress;
            }

            @Override
            public boolean onConsoleMessage(ConsoleMessage message) {
                if (message.messageLevel() == ConsoleMessage.MessageLevel.ERROR) {
                    pageConsoleError = message.message()
                            + " (" + message.sourceId() + ":" + message.lineNumber() + ")";
                }
                return true;
            }
        });
        view.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageStarted(WebView currentView, String url, android.graphics.Bitmap favicon) {
                currentPageUrl = url == null ? "" : url;
                pageLoaded = false;
                pageLoadError = null;
            }

            @Override
            public void onPageFinished(WebView currentView, String url) {
                currentPageUrl = url == null ? "" : url;
                pageLoaded = APP_URL.equals(url) || (url != null && url.startsWith(APP_URL));
            }

            @Override
            public void onReceivedError(
                    WebView currentView,
                    WebResourceRequest request,
                    WebResourceError error
            ) {
                if (request.isForMainFrame()) {
                    pageLoadError = "WebView main-frame error "
                            + error.getErrorCode() + ": " + error.getDescription()
                            + " [" + request.getUrl() + "]";
                }
            }

            @Override
            public void onReceivedHttpError(
                    WebView currentView,
                    WebResourceRequest request,
                    android.webkit.WebResourceResponse response
            ) {
                if (request.isForMainFrame()) {
                    pageLoadError = "WebView main-frame HTTP "
                            + response.getStatusCode() + " " + response.getReasonPhrase()
                            + " [" + request.getUrl() + "]";
                }
            }

            @Override
            public boolean onRenderProcessGone(
                    WebView currentView,
                    RenderProcessGoneDetail detail
            ) {
                return handleRendererProcessGone(currentView, detail);
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView currentView, WebResourceRequest request) {
                android.net.Uri target = request.getUrl();
                String host = target.getHost();
                boolean localHost = "127.0.0.1".equals(host) || "localhost".equals(host);
                boolean allowed = "http".equals(target.getScheme())
                        && localHost
                        && target.getPort() == SERVER_PORT;
                return !allowed;
            }
        });
        return view;
    }

    private boolean handleRendererProcessGone(
            WebView failedView,
            RenderProcessGoneDetail detail
    ) {
        pageLoaded = false;
        String failure = "WebView renderer exited (didCrash=" + detail.didCrash() + ")";
        if (failedView != webView) {
            failedView.destroy();
            return true;
        }

        // Android requires the failed WebView to be removed and destroyed when
        // onRenderProcessGone returns true. Never let Chromium's renderer crash
        // cascade into a fatal crash of the host Activity.
        if (rootView != null) {
            rootView.removeView(failedView);
        }
        failedView.destroy();
        webView = null;

        // Retry once after the renderer-gone callback has returned. Creating a
        // WebView synchronously inside this callback can race Chromium teardown.
        if (rendererRestartCount == 0 && hostStarted && !isFinishing()
                && !isDestroyed() && rootView != null) {
            rendererRestartCount++;
            rootView.post(() -> {
                if (isFinishing() || isDestroyed() || rootView == null) {
                    return;
                }
                WebView replacement = createConfiguredWebView();
                webView = replacement;
                rootView.addView(replacement, new FrameLayout.LayoutParams(
                        FrameLayout.LayoutParams.MATCH_PARENT,
                        FrameLayout.LayoutParams.MATCH_PARENT
                ));
                replacement.setVisibility(View.VISIBLE);
                replacement.loadUrl(APP_URL);
            });
            return true;
        }

        pageLoadError = failure + " after renderer restart";
        if (progressBar != null) {
            progressBar.setVisibility(View.GONE);
        }
        if (statusText != null) {
            statusText.setVisibility(View.VISIBLE);
            statusText.setText("تعطّل عارض واجهة الشطرنج. أعد فتح التطبيق.\n" + pageLoadError);
            statusText.setTextColor(Color.RED);
        }
        return true;
    }

    private void startEmbeddedApplication() {
        startupExecutor.execute(() -> {
            try {
                File webRoot = new File(getFilesDir(), "pychess-web");
                copyAssetDirectory("www", webRoot);

                if (!Python.isStarted()) {
                    Python.start(new AndroidPlatform(getApplicationContext()));
                }
                PyObject host = Python.getInstance().getModule("educational_arrows.android_host");
                PyObject result = host.callAttr("start", webRoot.getAbsolutePath(), SERVER_PORT);
                String localUrl = result.toString();
                if (!APP_URL.equals(localUrl)) {
                    throw new IllegalStateException("Unexpected local server address: " + localUrl);
                }
                hostStarted = true;

                runOnUiThread(() -> {
                    progressBar.setVisibility(View.GONE);
                    statusText.setVisibility(View.GONE);
                    webView.setVisibility(View.VISIBLE);
                    webView.loadUrl(APP_URL);
                });
            } catch (Throwable error) {
                startupError = error.getClass().getSimpleName() + ": "
                        + String.valueOf(error.getMessage());
                runOnUiThread(() -> {
                    progressBar.setVisibility(View.GONE);
                    statusText.setText(getString(R.string.startup_error) + "\n" + startupError);
                    statusText.setTextColor(Color.RED);
                });
            }
        });
    }

    private void copyAssetDirectory(String assetPath, File destination) throws Exception {
        String[] children = getAssets().list(assetPath);
        if (children == null || children.length == 0) {
            File parent = destination.getParentFile();
            if (parent != null && !parent.exists() && !parent.mkdirs()) {
                throw new IllegalStateException("Cannot create " + parent);
            }
            try (InputStream input = getAssets().open(assetPath);
                 FileOutputStream output = new FileOutputStream(destination)) {
                byte[] buffer = new byte[8192];
                int count;
                while ((count = input.read(buffer)) != -1) {
                    output.write(buffer, 0, count);
                }
            }
            return;
        }

        if (!destination.exists() && !destination.mkdirs()) {
            throw new IllegalStateException("Cannot create " + destination);
        }
        for (String child : children) {
            copyAssetDirectory(assetPath + "/" + child, new File(destination, child));
        }
    }

    public boolean isPageLoaded() {
        return pageLoaded;
    }

    public boolean isHostStarted() {
        return hostStarted;
    }

    public String getStartupError() {
        return startupError;
    }

    public String getPageLoadError() {
        return pageLoadError;
    }

    public String getPageConsoleError() {
        return pageConsoleError;
    }

    public String getCurrentPageUrl() {
        return currentPageUrl;
    }

    public int getPageProgress() {
        return pageProgress;
    }

    public WebView getGameWebView() {
        return webView;
    }

    public int getRendererRestartCount() {
        return rendererRestartCount;
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }

    @Override
    protected void onDestroy() {
        if (isFinishing() && hostStarted && Python.isStarted()) {
            new Thread(() -> {
                try {
                    Python.getInstance().getModule("educational_arrows.android_host").callAttr("stop");
                } catch (Throwable ignored) {
                    // The process is shutting down; there is no user-facing recovery action.
                }
            }, "pychess-android-shutdown").start();
        }
        if (webView != null) {
            webView.destroy();
        }
        startupExecutor.shutdown();
        super.onDestroy();
    }
}
