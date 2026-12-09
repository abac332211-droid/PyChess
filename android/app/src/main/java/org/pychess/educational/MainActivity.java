package org.pychess.educational;

import android.app.Activity;
import android.graphics.Color;
import android.os.Bundle;
import android.util.Log;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.ConsoleMessage;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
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
    private static final String TAG = "PyChess";
    private static final int MAX_RENDERER_RECOVERIES = 1;

    private final ExecutorService startupExecutor = Executors.newSingleThreadExecutor();

    private FrameLayout rootLayout;
    private WebView webView;
    private ProgressBar progressBar;
    private TextView statusText;
    private volatile boolean pageLoaded = false;
    private volatile boolean hostStarted = false;
    private volatile String startupError = null;
    private volatile String pageLoadError = null;
    private volatile String pageConsoleError = null;
    private volatile String currentPageUrl = "";
    private volatile int pageProgress = 0;
    private volatile int pageLoadCount = 0;
    private volatile int rendererCrashCount = 0;
    private volatile int rendererRecoveryAttempts = 0;
    private volatile boolean rendererRecoveryInProgress = false;
    private volatile String rendererCrashError = null;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        buildLoadingView();
        startEmbeddedApplication();
    }

    private void buildLoadingView() {
        rootLayout = new FrameLayout(this);
        rootLayout.setBackgroundColor(Color.WHITE);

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

        rootLayout.addView(webView, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
        ));
        rootLayout.addView(progressBar, progressParams);
        rootLayout.addView(statusText, statusParams);
        setContentView(rootLayout);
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
            public void onProgressChanged(WebView changedView, int newProgress) {
                if (changedView == webView) {
                    pageProgress = newProgress;
                }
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
            public void onPageStarted(WebView changedView, String url, android.graphics.Bitmap favicon) {
                if (changedView != webView) {
                    return;
                }
                currentPageUrl = url == null ? "" : url;
                pageLoaded = false;
                pageLoadCount++;
                pageLoadError = null;
                pageProgress = 0;
                rendererRecoveryInProgress = false;
                if (progressBar != null) {
                    progressBar.setVisibility(View.VISIBLE);
                }
                if (statusText != null) {
                    statusText.setText(getString(R.string.starting_engine));
                    statusText.setTextColor(Color.DKGRAY);
                    statusText.setVisibility(View.VISIBLE);
                }
            }

            @Override
            public void onPageFinished(WebView changedView, String url) {
                if (changedView != webView) {
                    return;
                }
                currentPageUrl = url == null ? "" : url;
                pageLoaded = APP_URL.equals(url) || (url != null && url.startsWith(APP_URL));
                if (pageLoaded) {
                    if (progressBar != null) {
                        progressBar.setVisibility(View.GONE);
                    }
                    if (statusText != null) {
                        statusText.setVisibility(View.GONE);
                    }
                }
            }

            @Override
            public void onReceivedError(
                    WebView changedView,
                    WebResourceRequest request,
                    WebResourceError error
            ) {
                if (changedView == webView && request.isForMainFrame()) {
                    pageLoadError = "WebView main-frame error "
                            + error.getErrorCode() + ": " + error.getDescription()
                            + " [" + request.getUrl() + "]";
                    showPageLoadFailure();
                }
            }

            @Override
            public void onReceivedHttpError(
                    WebView changedView,
                    WebResourceRequest request,
                    android.webkit.WebResourceResponse response
            ) {
                if (changedView == webView && request.isForMainFrame()) {
                    pageLoadError = "WebView main-frame HTTP "
                            + response.getStatusCode() + " " + response.getReasonPhrase()
                            + " [" + request.getUrl() + "]";
                    showPageLoadFailure();
                }
            }

            @Override
            public boolean onRenderProcessGone(
                    WebView changedView,
                    RenderProcessGoneDetail detail
            ) {
                return handleRendererProcessGone(changedView, detail);
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView changedView, WebResourceRequest request) {
                String host = request.getUrl().getHost();
                return host == null || !(host.equals("127.0.0.1") || host.equals("localhost"));
            }
        });

        return view;
    }

    /**
     * A WebView renderer is an isolated process and can exit independently of the app.
     * The callback must be handled for every affected WebView; otherwise Chromium may
     * terminate the host application. Discard the dead instance and make one bounded
     * recovery attempt instead of leaving a dead WebView in the view hierarchy.
     */
    private boolean handleRendererProcessGone(
            WebView crashedView,
            RenderProcessGoneDetail detail
    ) {
        rendererCrashCount++;
        boolean didCrash = detail != null && detail.didCrash();
        int priority = detail == null ? -1 : detail.rendererPriorityAtExit();
        rendererCrashError = "WebView renderer exited (didCrash=" + didCrash
                + ", priorityAtExit=" + priority + ")";
        pageLoaded = false;
        pageProgress = 0;
        pageLoadError = rendererCrashError;
        currentPageUrl = "";

        Log.e(TAG, rendererCrashError);

        if (crashedView.getParent() instanceof ViewGroup) {
            ((ViewGroup) crashedView.getParent()).removeView(crashedView);
        }
        if (webView == crashedView) {
            webView = null;
        }
        crashedView.destroy();

        boolean canRecover = !isFinishing()
                && !isDestroyed()
                && rootLayout != null
                && rendererRecoveryAttempts < MAX_RENDERER_RECOVERIES;

        if (!canRecover) {
            showRendererFailure();
            return true;
        }

        rendererRecoveryAttempts++;
        rendererRecoveryInProgress = true;
        try {
            WebView replacement = createConfiguredWebView();
            webView = replacement;
            rootLayout.addView(replacement, 0, new FrameLayout.LayoutParams(
                    FrameLayout.LayoutParams.MATCH_PARENT,
                    FrameLayout.LayoutParams.MATCH_PARENT
            ));
            replacement.setVisibility(hostStarted ? View.VISIBLE : View.GONE);

            if (progressBar != null) {
                progressBar.setVisibility(View.VISIBLE);
            }
            if (statusText != null) {
                statusText.setText(getString(R.string.starting_engine));
                statusText.setTextColor(Color.DKGRAY);
                statusText.setVisibility(View.VISIBLE);
            }

            if (hostStarted) {
                replacement.loadUrl(APP_URL);
            }
        } catch (RuntimeException recoveryError) {
            rendererRecoveryInProgress = false;
            pageLoadError = rendererCrashError + "; recovery failed: "
                    + recoveryError.getClass().getSimpleName() + ": "
                    + String.valueOf(recoveryError.getMessage());
            showRendererFailure();
        }
        return true;
    }

    private void showRendererFailure() {
        rendererRecoveryInProgress = false;
        pageLoaded = false;
        if (progressBar != null) {
            progressBar.setVisibility(View.GONE);
        }
        if (statusText != null) {
            statusText.setText("تعذّر استرداد واجهة الشطرنج. أعد فتح التطبيق.");
            statusText.setTextColor(Color.RED);
            statusText.setVisibility(View.VISIBLE);
        }
    }

    private void showPageLoadFailure() {
        pageLoaded = false;
        if (progressBar != null) {
            progressBar.setVisibility(View.GONE);
        }
        if (statusText != null) {
            statusText.setText("تعذر تحميل واجهة الشطرنج: " + pageLoadError);
            statusText.setTextColor(Color.RED);
            statusText.setVisibility(View.VISIBLE);
        }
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
                    if (isFinishing() || isDestroyed() || webView == null) {
                        return;
                    }
                    statusText.setText(getString(R.string.starting_engine));
                    statusText.setTextColor(Color.DKGRAY);
                    progressBar.setVisibility(View.VISIBLE);
                    statusText.setVisibility(View.VISIBLE);
                    webView.setVisibility(View.VISIBLE);
                    webView.loadUrl(APP_URL);
                });
            } catch (Throwable error) {
                startupError = error.getClass().getSimpleName() + ": "
                        + String.valueOf(error.getMessage());
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed()) {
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

    public int getPageLoadCount() {
        return pageLoadCount;
    }

    public int getRendererCrashCount() {
        return rendererCrashCount;
    }

    public int getRendererRecoveryAttempts() {
        return rendererRecoveryAttempts;
    }

    public String getRendererCrashError() {
        return rendererCrashError;
    }

    public boolean isRendererRecoveryInProgress() {
        return rendererRecoveryInProgress;
    }

    public boolean isRendererRecoveryExhausted() {
        return rendererCrashCount > rendererRecoveryAttempts;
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
            webView = null;
        }
        startupExecutor.shutdown();
        super.onDestroy();
    }
}
