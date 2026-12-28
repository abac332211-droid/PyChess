package org.pychess.educational;

import android.app.Activity;
import android.graphics.Color;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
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
import java.util.concurrent.atomic.AtomicBoolean;

public final class MainActivity extends Activity {
    private static final String TAG = "PyChessStartup";
    public static final int SERVER_PORT = 18765;
    private static final String APP_URL = "http://127.0.0.1:" + SERVER_PORT + "/";
    public static final long RENDERER_RECOVERY_TIMEOUT_MS = 60_000L;
    private static final Object WEB_ASSET_COPY_LOCK = new Object();
    private final ExecutorService startupExecutor = Executors.newSingleThreadExecutor();
    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final AtomicBoolean hostStopRequested = new AtomicBoolean(false);

    private FrameLayout rootView;
    private WebView webView;
    private ProgressBar progressBar;
    private volatile int rendererRestartCount = 0;
    private TextView statusText;
    private volatile boolean activityDestroyed = false;
    private volatile boolean activityChangingConfiguration = false;
    private Runnable rendererRecoveryTimeout;
    private volatile boolean pageLoaded = false;
    private volatile boolean hostStarted = false;
    private volatile String startupError = null;
    private volatile String pageLoadError = null;
    private volatile String pageConsoleError = null;
    private volatile String currentPageUrl = "";
    private volatile int pageProgress = 0;
    private volatile long rendererGoneAtElapsedRealtime = 0L;
    private volatile long rendererRecoveryStartedAtElapsedRealtime = 0L;
    private volatile long rendererRecoveryDeadlineElapsedRealtime = 0L;
    private volatile long rendererRecoveryCompletedAtElapsedRealtime = 0L;
    private volatile boolean rendererRecoveryFailed = false;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        long startedAt = SystemClock.elapsedRealtime();
        Log.i(TAG, "activity:onCreate begin");
        super.onCreate(savedInstanceState);
        buildLoadingView();
        Log.i(TAG, "activity:loading-view-ready elapsedMs="
                + (SystemClock.elapsedRealtime() - startedAt));
        startEmbeddedApplication();
        Log.i(TAG, "activity:startup-worker-submitted");
    }

    private void buildLoadingView() {
        rootView = new FrameLayout(this);
        rootView.setBackgroundColor(Color.WHITE);
        applySystemBarInsets(rootView);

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

        rootView.addView(progressBar, progressParams);
        rootView.addView(statusText, statusParams);
        setContentView(rootView);
    }

    private void applySystemBarInsets(View view) {
        // targetSdk 35 apps run edge-to-edge on Android 15+. Keep the WebView
        // and startup/error controls inside the usable display area rather than
        // allowing system bars or a display cutout to cover the chessboard.
        view.setOnApplyWindowInsetsListener((target, insets) -> {
            int left;
            int top;
            int right;
            int bottom;
            if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.R) {
                android.graphics.Insets safeArea = insets.getInsets(
                    WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout()
                );
                left = safeArea.left;
                top = safeArea.top;
                right = safeArea.right;
                bottom = safeArea.bottom;
            } else {
                left = insets.getSystemWindowInsetLeft();
                top = insets.getSystemWindowInsetTop();
                right = insets.getSystemWindowInsetRight();
                bottom = insets.getSystemWindowInsetBottom();
            }
            target.setPadding(left, top, right, bottom);
            return android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.R
                ? WindowInsets.CONSUMED
                : insets.consumeSystemWindowInsets();
        });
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
                if (currentView == webView) {
                    pageProgress = newProgress;
                }
            }

            @Override
            public boolean onConsoleMessage(ConsoleMessage message) {
                // Capture the WebView instance: WebChromeClient doesn't pass it to this callback.
                if (view == webView
                        && message.messageLevel() == ConsoleMessage.MessageLevel.ERROR) {
                    pageConsoleError = message.message()
                            + " (" + message.sourceId() + ":" + message.lineNumber() + ")";
                }
                return true;
            }
        });
        view.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageStarted(WebView currentView, String url, android.graphics.Bitmap favicon) {
                if (currentView != webView) {
                    return;
                }
                currentPageUrl = url == null ? "" : url;
                pageLoaded = false;
                pageLoadError = null;
                Log.i(TAG, "webview:onPageStarted url=" + currentPageUrl);
            }

            @Override
            public void onPageFinished(WebView currentView, String url) {
                if (currentView != webView) {
                    return;
                }
                currentPageUrl = url == null ? "" : url;
                if (rendererRecoveryFailed && rendererRestartCount > 0) {
                    pageLoaded = false;
                    Log.e(TAG, "webview:onPageFinished ignored-after-recovery-failure "
                            + rendererRecoveryDiagnostics(currentView));
                    return;
                }
                pageLoaded = APP_URL.equals(url) || (url != null && url.startsWith(APP_URL));
                Log.i(TAG, "webview:onPageFinished url=" + currentPageUrl
                        + " pageLoaded=" + pageLoaded + " progress=" + pageProgress);
                if (pageLoaded && currentView == webView) {
                    pageLoadError = null;
                    if (rendererRestartCount > 0) {
                        rendererRecoveryCompletedAtElapsedRealtime = SystemClock.elapsedRealtime();
                    }
                    cancelRendererRecoveryTimeout();
                    if (progressBar != null) progressBar.setVisibility(View.GONE);
                    if (statusText != null) statusText.setVisibility(View.GONE);
                }
            }

            @Override
            public void onReceivedError(
                    WebView currentView,
                    WebResourceRequest request,
                    WebResourceError error
            ) {
                if (currentView == webView && request.isForMainFrame()) {
                    if (rendererRestartCount > 0) rendererRecoveryFailed = true;
                    pageLoadError = "WebView main-frame error "
                            + error.getErrorCode() + ": " + error.getDescription()
                            + " [" + request.getUrl() + "]";
                    cancelRendererRecoveryTimeout();
                    Log.e(TAG, "webview:main-frame-error " + rendererRecoveryDiagnostics(currentView));
                    showWebViewFailure(pageLoadError);
                }
            }

            @Override
            public void onReceivedHttpError(
                    WebView currentView,
                    WebResourceRequest request,
                    android.webkit.WebResourceResponse response
            ) {
                if (currentView == webView && request.isForMainFrame()) {
                    if (rendererRestartCount > 0) rendererRecoveryFailed = true;
                    pageLoadError = "WebView main-frame HTTP "
                            + response.getStatusCode() + " " + response.getReasonPhrase()
                            + " [" + request.getUrl() + "]";
                    cancelRendererRecoveryTimeout();
                    Log.e(TAG, "webview:main-frame-http-error "
                            + rendererRecoveryDiagnostics(currentView));
                    showWebViewFailure(pageLoadError);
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
        String failure = "WebView renderer exited (didCrash=" + detail.didCrash() + ")";
        Log.e(TAG, "webview:renderer-gone didCrash=" + detail.didCrash()
                + " restartCount=" + rendererRestartCount);

        // An obsolete WebView was already detached and destroyed by its first
        // renderer-gone callback. Never destroy it twice or mutate active state.
        if (failedView != webView) {
            return true;
        }

        rendererGoneAtElapsedRealtime = SystemClock.elapsedRealtime();
        rendererRecoveryStartedAtElapsedRealtime = 0L;
        rendererRecoveryDeadlineElapsedRealtime = 0L;
        rendererRecoveryCompletedAtElapsedRealtime = 0L;
        rendererRecoveryFailed = false;
        pageLoaded = false;
        cancelRendererRecoveryTimeout();
        webView = null;
        detachAndDestroyWebView(failedView);

        if (activityDestroyed || isFinishing() || isDestroyed() || rootView == null) {
            return true;
        }

        // Retry once only. A timed recovery guard converts a hung replacement
        // into a visible diagnostic instead of leaving a blank screen forever.
        if (rendererRestartCount == 0 && hostStarted) {
            rendererRestartCount++;
            pageProgress = 0;
            currentPageUrl = "";
            pageLoadError = null;
            showRendererRestarting();

            boolean posted = rootView.post(() -> {
                if (activityDestroyed || isFinishing() || isDestroyed() || rootView == null) {
                    return;
                }
                try {
                    WebView replacement = createConfiguredWebView();
                    webView = replacement;
                    rootView.addView(replacement, new FrameLayout.LayoutParams(
                            FrameLayout.LayoutParams.MATCH_PARENT,
                            FrameLayout.LayoutParams.MATCH_PARENT
                    ));
                    replacement.setVisibility(View.VISIBLE);
                    rendererRecoveryStartedAtElapsedRealtime = SystemClock.elapsedRealtime();
                    rendererRecoveryDeadlineElapsedRealtime =
                            rendererRecoveryStartedAtElapsedRealtime + RENDERER_RECOVERY_TIMEOUT_MS;
                    Log.i(TAG, "webview:renderer-replacement-attached "
                            + rendererRecoveryDiagnostics(replacement));

                    Runnable timeout = () -> {
                        if (!activityDestroyed && webView == replacement && !pageLoaded) {
                            rendererRecoveryFailed = true;
                            pageLoadError = "WebView renderer recovery timed out after "
                                    + (RENDERER_RECOVERY_TIMEOUT_MS / 1000) + "s";
                            Log.e(TAG, "webview:renderer-recovery-timeout "
                                    + rendererRecoveryDiagnostics(replacement));
                            showWebViewFailure(pageLoadError);
                        }
                    };
                    rendererRecoveryTimeout = timeout;
                    mainHandler.postDelayed(timeout, RENDERER_RECOVERY_TIMEOUT_MS);

                    // Navigate only after the replacement is attached and has a live UI queue.
                    replacement.post(() -> {
                        if (!activityDestroyed && webView == replacement) {
                            try {
                                replacement.loadUrl(APP_URL);
                            } catch (Throwable error) {
                                rendererRecoveryFailed = true;
                                pageLoadError = failure + "; renderer reload failed: "
                                        + error.getClass().getSimpleName() + ": "
                                        + String.valueOf(error.getMessage());
                                Log.e(TAG, "webview:renderer-reload-failed "
                                        + rendererRecoveryDiagnostics(replacement), error);
                                cancelRendererRecoveryTimeout();
                                showWebViewFailure(pageLoadError);
                            }
                        }
                    });
                } catch (Throwable error) {
                    rendererRecoveryFailed = true;
                    pageLoadError = failure + "; renderer restart failed: "
                            + error.getClass().getSimpleName() + ": "
                            + String.valueOf(error.getMessage());
                    Log.e(TAG, "webview:renderer-restart-failed "
                            + rendererRecoveryDiagnostics(webView), error);
                    showWebViewFailure(pageLoadError);
                }
            });
            if (!posted) {
                rendererRecoveryFailed = true;
                pageLoadError = failure + "; renderer restart could not be scheduled";
                Log.e(TAG, "webview:renderer-restart-not-scheduled "
                        + rendererRecoveryDiagnostics(webView));
                showWebViewFailure(pageLoadError);
            }
            return true;
        }

        rendererRecoveryFailed = true;
        pageLoadError = failure + " after renderer restart";
        Log.e(TAG, "webview:renderer-second-failure "
                + rendererRecoveryDiagnostics(null));
        showWebViewFailure(pageLoadError);
        return true;
    }

    private String rendererRecoveryDiagnostics(WebView target) {
        long now = SystemClock.elapsedRealtime();
        long elapsedSinceRendererGone = rendererGoneAtElapsedRealtime > 0L
                ? Math.max(0L, now - rendererGoneAtElapsedRealtime) : -1L;
        boolean attachedToRoot = target != null && target.getParent() == rootView;
        boolean hasParent = target != null && target.getParent() != null;
        return "rendererRestartCount=" + rendererRestartCount
                + " replacementExists=" + (target != null)
                + " replacementAttachedToRoot=" + attachedToRoot
                + " replacementHasParent=" + hasParent
                + " pageLoaded=" + pageLoaded
                + " pageLoadError=" + pageLoadError
                + " pageProgress=" + pageProgress
                + " currentPageUrl=" + currentPageUrl
                + " hostStarted=" + hostStarted
                + " elapsedSinceRendererGoneMs=" + elapsedSinceRendererGone
                + " recoveryStartedAtElapsedRealtime=" + rendererRecoveryStartedAtElapsedRealtime
                + " recoveryDeadlineElapsedRealtime=" + rendererRecoveryDeadlineElapsedRealtime
                + " recoveryCompletedAtElapsedRealtime=" + rendererRecoveryCompletedAtElapsedRealtime
                + " recoveryFailed=" + rendererRecoveryFailed;
    }

    private void detachAndDestroyWebView(WebView view) {
        if (view == null) return;
        if (view.getParent() instanceof ViewGroup) {
            ((ViewGroup) view.getParent()).removeView(view);
        }
        view.stopLoading();
        view.destroy();
    }

    private void cancelRendererRecoveryTimeout() {
        if (rendererRecoveryTimeout != null) {
            mainHandler.removeCallbacks(rendererRecoveryTimeout);
            rendererRecoveryTimeout = null;
        }
    }

    private void showRendererRestarting() {
        if (progressBar != null) progressBar.setVisibility(View.VISIBLE);
        if (statusText != null) {
            statusText.setText("تعطّل عارض الواجهة؛ جارٍ إعادة تشغيله...");
            statusText.setTextColor(Color.DKGRAY);
            statusText.setVisibility(View.VISIBLE);
        }
    }

    private void showWebViewFailure(String message) {
        if (progressBar != null) progressBar.setVisibility(View.GONE);
        if (statusText != null) {
            statusText.setText("تعذّر تحميل واجهة الشطرنج. أعد فتح التطبيق.\n" + message);
            statusText.setTextColor(Color.RED);
            statusText.setVisibility(View.VISIBLE);
        }
    }

    private void stopEmbeddedHostAsync() {
        if (!hostStarted || !Python.isStarted()
                || !hostStopRequested.compareAndSet(false, true)) return;
        Thread shutdownThread = new Thread(() -> {
            try {
                Python.getInstance().getModule("educational_arrows.android_host").callAttr("stop");
            } catch (Throwable ignored) {
                // The host may already be stopped while the Activity is shutting down.
            }
        }, "pychess-android-shutdown");
        shutdownThread.setDaemon(true);
        shutdownThread.start();
    }

    private void startEmbeddedApplication() {
        startupExecutor.execute(() -> {
            long workerStartedAt = SystemClock.elapsedRealtime();
            try {
                File webRoot = new File(getFilesDir(), "pychess-web");
                Log.i(TAG, "startup:asset-copy begin");
                if (activityDestroyed) return;
                synchronized (WEB_ASSET_COPY_LOCK) {
                    if (activityDestroyed) return;
                    copyAssetDirectory("www", webRoot);
                }
                Log.i(TAG, "startup:asset-copy complete elapsedMs="
                        + (SystemClock.elapsedRealtime() - workerStartedAt));

                if (!Python.isStarted()) {
                    long pythonStartedAt = SystemClock.elapsedRealtime();
                    Log.i(TAG, "startup:chaquopy-start begin");
                    Python.start(new AndroidPlatform(getApplicationContext()));
                    Log.i(TAG, "startup:chaquopy-start complete elapsedMs="
                            + (SystemClock.elapsedRealtime() - pythonStartedAt));
                }
                long importStartedAt = SystemClock.elapsedRealtime();
                Log.i(TAG, "startup:python-host-import begin");
                PyObject host = Python.getInstance().getModule("educational_arrows.android_host");
                Log.i(TAG, "startup:python-host-import complete elapsedMs="
                        + (SystemClock.elapsedRealtime() - importStartedAt));
                long hostStartedAt = SystemClock.elapsedRealtime();
                Log.i(TAG, "startup:python-host-start begin");
                PyObject result = host.callAttr("start", webRoot.getAbsolutePath(), SERVER_PORT);
                Log.i(TAG, "startup:python-host-start complete elapsedMs="
                        + (SystemClock.elapsedRealtime() - hostStartedAt));
                String localUrl = result.toString();
                if (!APP_URL.equals(localUrl)) {
                    throw new IllegalStateException("Unexpected local server address: " + localUrl);
                }
                hostStarted = true;
                Log.i(TAG, "startup:host-ready totalElapsedMs="
                        + (SystemClock.elapsedRealtime() - workerStartedAt));
                if (activityDestroyed) {
                    if (!activityChangingConfiguration) {
                        stopEmbeddedHostAsync();
                    }
                    return;
                }

                runOnUiThread(() -> {
                    if (activityDestroyed || isFinishing() || isDestroyed()
                            || rootView == null) {
                        if (!activityChangingConfiguration) {
                            stopEmbeddedHostAsync();
                        }
                        return;
                    }

                    WebView initialWebView = null;
                    try {
                        long webViewStartedAt = SystemClock.elapsedRealtime();
                        Log.i(TAG, "startup:webview-create begin after embedded host ready");
                        initialWebView = createConfiguredWebView();
                        webView = initialWebView;
                        rootView.addView(initialWebView, new FrameLayout.LayoutParams(
                                FrameLayout.LayoutParams.MATCH_PARENT,
                                FrameLayout.LayoutParams.MATCH_PARENT
                        ));
                        Log.i(TAG, "startup:webview-create complete elapsedMs="
                                + (SystemClock.elapsedRealtime() - webViewStartedAt));

                        progressBar.setVisibility(View.GONE);
                        statusText.setVisibility(View.GONE);
                        initialWebView.setVisibility(View.VISIBLE);
                        initialWebView.loadUrl(APP_URL);
                        Log.i(TAG, "startup:webview-load requested url=" + APP_URL);
                    } catch (Throwable error) {
                        if (initialWebView != null) {
                            if (webView == initialWebView) {
                                webView = null;
                            }
                            detachAndDestroyWebView(initialWebView);
                        }
                        pageLoadError = "WebView initialization failed: "
                                + error.getClass().getSimpleName() + ": "
                                + String.valueOf(error.getMessage());
                        Log.e(TAG, "startup:webview-init failed", error);
                        showWebViewFailure(pageLoadError);
                    }
                });
            } catch (Throwable error) {
                startupError = error.getClass().getSimpleName() + ": "
                        + String.valueOf(error.getMessage());
                Log.e(TAG, "startup:failed totalElapsedMs="
                        + (SystemClock.elapsedRealtime() - workerStartedAt), error);
                runOnUiThread(() -> {
                    if (activityDestroyed || isFinishing() || isDestroyed()
                            || statusText == null || progressBar == null) {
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

    public int getRendererRestartCount() {
        return rendererRestartCount;
    }

    public long getRendererGoneAtElapsedRealtime() {
        return rendererGoneAtElapsedRealtime;
    }

    public long getRendererRecoveryDeadlineElapsedRealtime() {
        return rendererRecoveryDeadlineElapsedRealtime;
    }

    public long getRendererRecoveryCompletedAtElapsedRealtime() {
        return rendererRecoveryCompletedAtElapsedRealtime;
    }

    public boolean isRendererRecoveryFailed() {
        return rendererRecoveryFailed;
    }

    public String getRendererRecoveryDiagnostics() {
        return rendererRecoveryDiagnostics(webView);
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
        activityChangingConfiguration = isChangingConfigurations();
        activityDestroyed = true;
        cancelRendererRecoveryTimeout();
        startupExecutor.shutdownNow();

        WebView oldWebView = webView;
        webView = null;
        detachAndDestroyWebView(oldWebView);
        if (rootView != null) rootView.removeAllViews();
        rootView = null;
        progressBar = null;
        statusText = null;

        // Keep the embedded server alive only while Android recreates this Activity.
        if (!isChangingConfigurations()) stopEmbeddedHostAsync();
        super.onDestroy();
    }
}
