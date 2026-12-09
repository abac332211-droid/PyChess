package org.pychess.educational;

import android.app.Activity;
import android.graphics.Color;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.ViewParent;
import android.webkit.ConsoleMessage;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.RenderProcessGoneDetail;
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
import java.util.concurrent.atomic.AtomicLong;

public final class MainActivity extends Activity {
    public static final int SERVER_PORT = 18765;
    private static final String APP_URL = "http://127.0.0.1:" + SERVER_PORT + "/";
    private static final AtomicLong HOST_SESSION_SEQUENCE = new AtomicLong();
    private final String hostSessionId = "activity-" + HOST_SESSION_SEQUENCE.incrementAndGet();
    private final ExecutorService startupExecutor = Executors.newSingleThreadExecutor();

    private WebView webView;
    private ProgressBar progressBar;
    private TextView statusText;
    private volatile boolean pageLoaded = false;
    private volatile boolean hostStarted = false;
    private volatile boolean destroyed = false;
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
        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Color.WHITE);

        webView = new WebView(this);
        webView.setId(R.id.game_web_view);
        webView.setVisibility(View.GONE);
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setDatabaseEnabled(false);
        webView.setOverScrollMode(View.OVER_SCROLL_NEVER);
        webView.setBackgroundColor(Color.WHITE);
        WebView.setWebContentsDebuggingEnabled(BuildConfig.DEBUG);
        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onProgressChanged(WebView view, int newProgress) {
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
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageStarted(WebView view, String url, android.graphics.Bitmap favicon) {
                currentPageUrl = url == null ? "" : url;
                pageLoaded = false;
                pageLoadError = null;
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                currentPageUrl = url == null ? "" : url;
                pageLoaded = APP_URL.equals(url) || (url != null && url.startsWith(APP_URL));
            }

            @Override
            public void onReceivedError(
                    WebView view,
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
                    WebView view,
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
            public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
                // A WebView renderer can exit independently of the Activity process.
                // Consume the callback, remove the dead WebView, and expose a precise
                // failure instead of allowing Chromium's unhandled-renderer crash path
                // to terminate the whole Android application.
                pageLoaded = false;
                boolean crashed = detail != null && detail.didCrash();
                int priority = detail == null ? -1 : detail.rendererPriorityAtExit();
                pageLoadError = "WebView renderer exited (crashed=" + crashed
                        + ", priority=" + priority + ")";
                if (view == webView) {
                    ViewParent parent = view.getParent();
                    if (parent instanceof ViewGroup) {
                        ((ViewGroup) parent).removeView(view);
                    }
                    webView = null;
                    view.destroy();
                }
                if (progressBar != null) {
                    progressBar.setVisibility(View.GONE);
                }
                if (statusText != null) {
                    statusText.setVisibility(View.VISIBLE);
                    statusText.setText(getString(R.string.startup_error) + "\\n" + pageLoadError);
                    statusText.setTextColor(Color.RED);
                }
                return true;
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                String host = request.getUrl().getHost();
                return host == null || !(host.equals("127.0.0.1") || host.equals("localhost"));
            }
        });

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

        root.addView(webView, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
        ));
        root.addView(progressBar, progressParams);
        root.addView(statusText, statusParams);
        setContentView(root);
    }

    private void startEmbeddedApplication() {
        startupExecutor.execute(() -> {
            try {
                if (destroyed) {
                    return;
                }
                File webRoot = new File(getFilesDir(), "pychess-web");
                copyAssetDirectory("www", webRoot);

                if (destroyed) {
                    return;
                }
                if (!Python.isStarted()) {
                    Python.start(new AndroidPlatform(getApplicationContext()));
                }
                PyObject host = Python.getInstance().getModule("educational_arrows.android_host");
                if (destroyed) {
                    return;
                }
                PyObject result = host.callAttr(
                        "start", webRoot.getAbsolutePath(), SERVER_PORT, hostSessionId
                );
                if (destroyed) {
                    // onDestroy may have raced the start call. The session fence
                    // prevents this stale Activity from stopping a newer owner.
                    host.callAttr("stop", hostSessionId);
                    return;
                }
                String localUrl = result.toString();
                if (!APP_URL.equals(localUrl)) {
                    throw new IllegalStateException("Unexpected local server address: " + localUrl);
                }
                hostStarted = true;

                runOnUiThread(() -> {
                    if (destroyed) {
                        return;
                    }
                    progressBar.setVisibility(View.GONE);
                    statusText.setVisibility(View.GONE);
                    webView.setVisibility(View.VISIBLE);
                    webView.loadUrl(APP_URL);
                });
            } catch (Throwable error) {
                if (destroyed) {
                    return;
                }
                startupError = error.getClass().getSimpleName() + ": "
                        + String.valueOf(error.getMessage());
                runOnUiThread(() -> {
                    if (destroyed) {
                        return;
                    }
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
        destroyed = true;
        if (Python.isStarted()) {
            new Thread(() -> {
                try {
                    Python.getInstance().getModule("educational_arrows.android_host")
                            .callAttr("stop", hostSessionId);
                } catch (Throwable ignored) {
                    // The Activity is gone; a later Activity owns a distinct session ID.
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
