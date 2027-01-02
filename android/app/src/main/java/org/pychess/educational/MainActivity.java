package org.pychess.educational;

import android.app.Activity;
import android.graphics.Color;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.system.ErrnoException;
import android.system.Os;
import android.util.Base64;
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
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.ProgressBar;
import android.widget.TextView;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.Arrays;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicLong;

public final class MainActivity extends Activity {
    private static final String TAG = "PyChessStartup";
    private static final int REQUESTED_SERVER_PORT = 0;
    private volatile String appUrl = "";
    private volatile File webRoot;
    // CI evidence shows a valid replacement load can take ~71s on the API-30 emulator.
    // Keep recovery alive long enough for slow WebView providers while still failing closed.
    private static final long RENDERER_RECOVERY_TIMEOUT_MS = 120_000L;
    // Some older WebView providers can deliver a main-frame error just before
    // onPageStarted for the same navigation.
    private static final long PENDING_MAIN_FRAME_ERROR_TTL_MS = 10_000L;
    private static final Object WEB_ASSET_COPY_LOCK = new Object();
    private static final Object HOST_SESSION_LOCK = new Object();
    private static String hostSessionToken;
    private static final AtomicLong HOST_ACTIVITY_GENERATION = new AtomicLong();
    private long activityGeneration;
    private final ExecutorService startupExecutor = Executors.newSingleThreadExecutor();
    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final AtomicBoolean hostStopRequested = new AtomicBoolean(false);

    private FrameLayout rootView;
    private WebView webView;
    private ProgressBar progressBar;
    private Button retryButton;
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
    // Retain the failed main-frame URL so a delayed onPageFinished callback
    // cannot clear the visible failure for that same navigation.
    private volatile String failedMainFrameUrl = "";
    // Correlate an error callback that arrives just before onPageStarted.
    private volatile String pendingMainFrameErrorUrl = "";
    private volatile String pendingMainFrameErrorMessage = null;
    private volatile long pendingMainFrameErrorAtMs = 0L;
    private volatile int pageProgress = 0;
    private volatile long pageLoadGeneration = 0L;

    private static String createHostSessionToken() {
        byte[] randomBytes = new byte[32];
        new SecureRandom().nextBytes(randomBytes);
        return Base64.encodeToString(
                randomBytes,
                Base64.URL_SAFE | Base64.NO_WRAP | Base64.NO_PADDING
        );
    }

    private static String ensureHostSessionTokenLocked() {
        if (hostSessionToken == null) {
            hostSessionToken = createHostSessionToken();
        }
        return hostSessionToken;
    }

    private static String currentHostSessionToken() {
        synchronized (HOST_SESSION_LOCK) {
            return hostSessionToken;
        }
    }

    private static String validateLocalServerUrl(String value) throws Exception {
        URI uri = new URI(value);
        if (!"http".equals(uri.getScheme())
                || !"127.0.0.1".equals(uri.getHost())
                || uri.getPort() < 1
                || uri.getPort() > 65535
                || !"/".equals(uri.getRawPath())
                || uri.getRawUserInfo() != null
                || uri.getRawQuery() != null
                || uri.getRawFragment() != null) {
            throw new IllegalStateException("Unexpected local server address: " + value);
        }
        return uri.toASCIIString();
    }

    private boolean isAllowedLocalNavigation(android.net.Uri target) {
        String activeUrl = appUrl;
        if (activeUrl == null || activeUrl.isEmpty()) return false;
        android.net.Uri active = android.net.Uri.parse(activeUrl);
        return "http".equals(target.getScheme())
                && "127.0.0.1".equals(target.getHost())
                && target.getPort() > 0
                && target.getPort() == active.getPort()
                && target.getUserInfo() == null;
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        long startedAt = SystemClock.elapsedRealtime();
        Log.i(TAG, "activity:onCreate begin");
        super.onCreate(savedInstanceState);
        activityGeneration = HOST_ACTIVITY_GENERATION.incrementAndGet();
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

        retryButton = new Button(this);
        retryButton.setText("إعادة المحاولة");
        retryButton.setVisibility(View.GONE);
        retryButton.setOnClickListener(view -> retryMainFrameNavigation());
        FrameLayout.LayoutParams retryParams = new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL
        );
        retryParams.bottomMargin = 32;

        rootView.addView(progressBar, progressParams);
        rootView.addView(statusText, statusParams);
        rootView.addView(retryButton, retryParams);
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
        settings.setUserAgentString(settings.getUserAgentString() + " PyChessAndroidHost/1");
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
                handleMainFramePageStarted(currentView, url);
            }

            @Override
            public void onPageFinished(WebView currentView, String url) {
                handleMainFramePageFinished(currentView, url);
            }

            @Override
            public void onReceivedError(
                    WebView currentView,
                    WebResourceRequest request,
                    WebResourceError error
            ) {
                if (currentView == webView && request.isForMainFrame()) {
                    String failedUrl = request.getUrl().toString();
                    String message = "WebView main-frame error "
                            + error.getErrorCode() + ": " + error.getDescription()
                            + " [" + request.getUrl() + "]";
                    handleMainFrameNavigationError(currentView, failedUrl, message);
                }
            }

            @Override
            public void onReceivedHttpError(
                    WebView currentView,
                    WebResourceRequest request,
                    android.webkit.WebResourceResponse response
            ) {
                if (currentView == webView && request.isForMainFrame()) {
                    String failedUrl = request.getUrl().toString();
                    String message = "WebView main-frame HTTP "
                            + response.getStatusCode() + " " + response.getReasonPhrase()
                            + " [" + request.getUrl() + "]";
                    handleMainFrameNavigationError(currentView, failedUrl, message);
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
                return !isAllowedLocalNavigation(request.getUrl());
            }
        });
        return view;
    }


    private void handleMainFrameNavigationError(
            WebView currentView,
            String failedUrl,
            String message
    ) {
        if (currentView != webView) {
            return;
        }
        if (failedUrl.equals(currentPageUrl)) {
            clearPendingMainFrameError();
            failedMainFrameUrl = failedUrl;
            pageLoaded = false;
            pageLoadError = message;
            Log.w(TAG, "webview:main-frame-error applied url=" + failedUrl
                    + " message=" + message);
            cancelRendererRecoveryTimeout();
            showWebViewFailure(pageLoadError);
            return;
        }

        // Some WebView providers emit a main-frame error just before the
        // matching onPageStarted callback. Preserve the error briefly rather
        // than dropping it solely because currentPageUrl has not caught up.
        if (failedUrl.equals(pendingMainFrameErrorUrl)
                && pendingMainFrameErrorMessage != null
                && pendingMainFrameErrorMessage.startsWith("WebView main-frame HTTP ")
                && !message.startsWith("WebView main-frame HTTP ")) {
            Log.w(TAG, "webview:main-frame-error kept more specific pending HTTP failure url="
                    + failedUrl);
            return;
        }
        pendingMainFrameErrorUrl = failedUrl;
        pendingMainFrameErrorMessage = message;
        pendingMainFrameErrorAtMs = SystemClock.elapsedRealtime();
        Log.w(TAG, "webview:main-frame-error deferred pending matching page-start url="
                + failedUrl + " current=" + currentPageUrl);
    }

    private void clearPendingMainFrameError() {
        pendingMainFrameErrorUrl = "";
        pendingMainFrameErrorMessage = null;
        pendingMainFrameErrorAtMs = 0L;
    }

    private void handleMainFramePageStarted(WebView currentView, String url) {
        if (currentView != webView) {
            return;
        }
        pageLoadGeneration += 1L;
        String startedUrl = url == null ? "" : url;
        long pendingAgeMs = SystemClock.elapsedRealtime() - pendingMainFrameErrorAtMs;
        if (startedUrl.equals(pendingMainFrameErrorUrl)
                && pendingMainFrameErrorMessage != null
                && pendingAgeMs >= 0
                && pendingAgeMs <= PENDING_MAIN_FRAME_ERROR_TTL_MS) {
            String pendingMessage = pendingMainFrameErrorMessage;
            clearPendingMainFrameError();
            currentPageUrl = startedUrl;
            failedMainFrameUrl = startedUrl;
            pageLoaded = false;
            pageLoadError = pendingMessage;
            Log.w(TAG, "webview:onPageStarted matched early main-frame error url="
                    + startedUrl + " ageMs=" + pendingAgeMs);
            cancelRendererRecoveryTimeout();
            showWebViewFailure(pageLoadError);
            return;
        }
        if (!pendingMainFrameErrorUrl.isEmpty()) {
            Log.w(TAG, "webview:onPageStarted discarded unmatched/expired pending error url="
                    + pendingMainFrameErrorUrl + " started=" + startedUrl
                    + " ageMs=" + pendingAgeMs);
            clearPendingMainFrameError();
        }

        currentPageUrl = startedUrl;
        pageLoaded = false;

        // WebView callbacks identify a navigation by URL, not by a unique
        // request ID. Keep the failure fence when the same URL is retried so
        // a delayed finish from the failed attempt cannot be mistaken for it.
        if (!startedUrl.equals(failedMainFrameUrl)) {
            failedMainFrameUrl = "";
            pageLoadError = null;
        } else {
            Log.w(TAG, "webview:onPageStarted retained failure fence for same URL url="
                    + startedUrl);
        }
        Log.i(TAG, "webview:onPageStarted url=" + currentPageUrl);
    }

    private void handleMainFramePageFinished(WebView currentView, String url) {
        if (currentView != webView) {
            return;
        }
        String finishedUrl = url == null ? "" : url;
        if (!finishedUrl.equals(currentPageUrl)) {
            Log.w(TAG, "webview:onPageFinished ignored stale URL url=" + finishedUrl
                    + " current=" + currentPageUrl);
            return;
        }
        if (finishedUrl.equals(failedMainFrameUrl)) {
            pageLoaded = false;
            Log.w(TAG, "webview:onPageFinished ignored for failed URL url="
                    + finishedUrl);
            return;
        }
        if (pageLoadError != null) {
            pageLoaded = false;
            Log.w(TAG, "webview:onPageFinished ignored after main-frame error url="
                    + finishedUrl + " error=" + pageLoadError);
            return;
        }
        if (!appUrl.equals(finishedUrl)) {
            pageLoaded = false;
            Log.w(TAG, "webview:onPageFinished refused session injection for unexpected URL="
                    + finishedUrl);
            return;
        }

        String token = currentHostSessionToken();
        if (token == null) {
            pageLoadError = "Android host session token is unavailable";
            Log.e(TAG, "webview:session-injection failed because host token is unavailable");
            showWebViewFailure(pageLoadError);
            return;
        }

        final long generation = pageLoadGeneration;
        final String script = "(function(){"
                + "if (typeof window.__pyChessSetSessionToken !== 'function') return false;"
                + "return window.__pyChessSetSessionToken(" + JSONObject.quote(token) + ");"
                + "})()";
        pageLoaded = false;
        try {
            currentView.evaluateJavascript(script, result -> {
                if (currentView != webView
                        || generation != pageLoadGeneration
                        || !finishedUrl.equals(currentPageUrl)
                        || activityDestroyed) {
                    return;
                }
                if (!"true".equals(result)) {
                    pageLoadError = "WebView did not accept the Android session token";
                    Log.e(TAG, "webview:session-injection rejected by page bootstrap");
                    showWebViewFailure(pageLoadError);
                    return;
                }
                pageLoaded = true;
                pageLoadError = null;
                Log.i(TAG, "webview:onPageFinished authenticated page ready url="
                        + finishedUrl + " progress=" + pageProgress);
                cancelRendererRecoveryTimeout();
                if (progressBar != null) progressBar.setVisibility(View.GONE);
                if (statusText != null) statusText.setVisibility(View.GONE);
                if (retryButton != null) retryButton.setVisibility(View.GONE);
            });
        } catch (Throwable error) {
            pageLoadError = "WebView session initialization failed: "
                    + error.getClass().getSimpleName();
            Log.e(TAG, "webview:session-injection evaluation failed", error);
            showWebViewFailure(pageLoadError);
        }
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

        pageLoaded = false;
        clearPendingMainFrameError();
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
            // The replacement WebView is a new callback source. Old callbacks
            // are fenced by currentView != webView, so do not carry the old
            // WebView's failed-URL fence into the replacement navigation.
            failedMainFrameUrl = "";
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

                    // The new WebView is now the topmost FrameLayout child.
                    // Keep renderer-restart feedback above it until the page is ready.
                    if (statusText != null) statusText.bringToFront();
                    if (progressBar != null) progressBar.bringToFront();

                    Runnable timeout = () -> {
                        if (!activityDestroyed && webView == replacement && !pageLoaded) {
                            pageLoadError = "WebView renderer recovery timed out after "
                                    + (RENDERER_RECOVERY_TIMEOUT_MS / 1000) + "s";
                            showWebViewFailure(pageLoadError);
                        }
                    };
                    rendererRecoveryTimeout = timeout;
                    mainHandler.postDelayed(timeout, RENDERER_RECOVERY_TIMEOUT_MS);

                    // Navigate only after the replacement is attached and has a live UI queue.
                    replacement.post(() -> {
                        if (!activityDestroyed && webView == replacement) {
                            try {
                                replacement.loadUrl(appUrl);
                            } catch (Throwable error) {
                                pageLoadError = failure + "; renderer reload failed: "
                                        + error.getClass().getSimpleName() + ": "
                                        + String.valueOf(error.getMessage());
                                cancelRendererRecoveryTimeout();
                                showWebViewFailure(pageLoadError);
                            }
                        }
                    });
                } catch (Throwable error) {
                    pageLoadError = failure + "; renderer restart failed: "
                            + error.getClass().getSimpleName() + ": "
                            + String.valueOf(error.getMessage());
                    showWebViewFailure(pageLoadError);
                }
            });
            if (!posted) {
                pageLoadError = failure + "; renderer restart could not be scheduled";
                showWebViewFailure(pageLoadError);
            }
            return true;
        }

        pageLoadError = failure + " after renderer restart";
        showWebViewFailure(pageLoadError);
        return true;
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
        if (retryButton != null) retryButton.setVisibility(View.GONE);
        if (progressBar != null) progressBar.setVisibility(View.VISIBLE);
        if (statusText != null) {
            statusText.setText("تعطّل عارض الواجهة؛ جارٍ إعادة تشغيله...");
            statusText.setTextColor(Color.DKGRAY);
            statusText.setVisibility(View.VISIBLE);
            statusText.bringToFront();
        }
        if (progressBar != null) progressBar.bringToFront();
    }

    private void retryMainFrameNavigation() {
        if (activityDestroyed || isFinishing() || isDestroyed() || rootView == null) {
            return;
        }

        // A WebView callback contains its source WebView and URL, but no
        // per-navigation ID. A same-URL retry on the same WebView is ambiguous:
        // a late finish from the failed attempt is indistinguishable from the
        // successful retry. Use a fresh WebView as the attempt identity.
        String retryUrl = !failedMainFrameUrl.isEmpty()
                ? failedMainFrameUrl
                : (!currentPageUrl.isEmpty() ? currentPageUrl : appUrl);
        WebView previousView = webView;
        WebView replacement;
        try {
            replacement = createConfiguredWebView();
        } catch (Throwable error) {
            pageLoadError = "WebView retry initialization failed: "
                    + error.getClass().getSimpleName() + ": "
                    + String.valueOf(error.getMessage());
            showWebViewFailure(pageLoadError);
            return;
        }

        cancelRendererRecoveryTimeout();
        clearPendingMainFrameError();
        pageLoaded = false;
        pageProgress = 0;
        currentPageUrl = "";
        failedMainFrameUrl = "";
        pageLoadError = null;

        // Switch identity before stopping the old instance. Any late callback
        // from previousView now fails the existing currentView != webView guard.
        webView = replacement;
        if (previousView != null) {
            detachAndDestroyWebView(previousView);
        }

        try {
            rootView.addView(replacement, new FrameLayout.LayoutParams(
                    FrameLayout.LayoutParams.MATCH_PARENT,
                    FrameLayout.LayoutParams.MATCH_PARENT
            ));
            replacement.setVisibility(View.VISIBLE);
        } catch (Throwable error) {
            webView = null;
            detachAndDestroyWebView(replacement);
            currentPageUrl = retryUrl;
            failedMainFrameUrl = retryUrl;
            pageLoadError = "WebView retry attachment failed: "
                    + error.getClass().getSimpleName() + ": "
                    + String.valueOf(error.getMessage());
            showWebViewFailure(pageLoadError);
            return;
        }

        if (progressBar != null) progressBar.setVisibility(View.VISIBLE);
        if (statusText != null) {
            statusText.setText("جارٍ إعادة تحميل واجهة الشطرنج...");
            statusText.setTextColor(Color.DKGRAY);
            statusText.setVisibility(View.VISIBLE);
            statusText.bringToFront();
        }
        if (progressBar != null) progressBar.bringToFront();
        if (retryButton != null) retryButton.setVisibility(View.GONE);

        Runnable timeout = () -> {
            if (!activityDestroyed && webView == replacement && !pageLoaded) {
                pageLoadError = "WebView retry timed out after "
                        + (RENDERER_RECOVERY_TIMEOUT_MS / 1000) + "s";
                showWebViewFailure(pageLoadError);
            }
        };
        rendererRecoveryTimeout = timeout;
        mainHandler.postDelayed(timeout, RENDERER_RECOVERY_TIMEOUT_MS);

        boolean posted = replacement.post(() -> {
            if (activityDestroyed || webView != replacement) {
                return;
            }
            try {
                replacement.loadUrl(retryUrl);
                Log.i(TAG, "webview:retry requested url=" + retryUrl
                        + " withReplacement=true");
            } catch (Throwable error) {
                currentPageUrl = retryUrl;
                failedMainFrameUrl = retryUrl;
                pageLoadError = "WebView retry failed: "
                        + error.getClass().getSimpleName() + ": "
                        + String.valueOf(error.getMessage());
                cancelRendererRecoveryTimeout();
                showWebViewFailure(pageLoadError);
            }
        });
        if (!posted && webView == replacement) {
            currentPageUrl = retryUrl;
            failedMainFrameUrl = retryUrl;
            pageLoadError = "WebView retry could not be scheduled";
            cancelRendererRecoveryTimeout();
            showWebViewFailure(pageLoadError);
        }
    }

    private void showWebViewFailure(String message) {
        pageLoaded = false;
        // Keep the failed WebView from covering the visible error message.
        if (webView != null) webView.setVisibility(View.GONE);
        if (progressBar != null) progressBar.setVisibility(View.GONE);
        if (statusText != null) {
            statusText.setText("تعذّر تحميل واجهة الشطرنج. أعد المحاولة أو أعد فتح التطبيق.\n" + message);
            statusText.setTextColor(Color.RED);
            statusText.setVisibility(View.VISIBLE);
            statusText.bringToFront();
        }
        if (retryButton != null) {
            retryButton.setVisibility(View.VISIBLE);
            retryButton.bringToFront();
        }
        if (rootView != null) rootView.invalidate();
    }

    private void stopEmbeddedHostAsync() {
        if (!hostStarted || !hostStopRequested.compareAndSet(false, true)) return;
        Thread shutdownThread = new Thread(() -> {
            synchronized (HOST_SESSION_LOCK) {
                if (activityGeneration != HOST_ACTIVITY_GENERATION.get()) {
                    Log.i(TAG, "android-host:shutdown skipped; a newer Activity owns the session");
                    return;
                }
                try {
                    if (Python.isStarted()) {
                        Python.getInstance().getModule("educational_arrows.android_host").callAttr("stop");
                    }
                } catch (Throwable error) {
                    Log.w(TAG, "android-host:shutdown failed", error);
                } finally {
                    hostSessionToken = null;
                    appUrl = "";
                    webRoot = null;
                }
            }
        }, "pychess-android-shutdown");
        shutdownThread.setDaemon(true);
        shutdownThread.start();
    }

    private void startEmbeddedApplication() {
        startupExecutor.execute(() -> {
            long workerStartedAt = SystemClock.elapsedRealtime();
            try {
                Log.i(TAG, "startup:asset-stage begin");
                if (activityDestroyed || activityGeneration != HOST_ACTIVITY_GENERATION.get()) return;
                File preparedWebRoot;
                synchronized (WEB_ASSET_COPY_LOCK) {
                    if (activityDestroyed || activityGeneration != HOST_ACTIVITY_GENERATION.get()) return;
                    preparedWebRoot = prepareVersionedWebAssets();
                    webRoot = preparedWebRoot;
                }
                Log.i(TAG, "startup:asset-stage complete root=" + preparedWebRoot.getName()
                        + " elapsedMs=" + (SystemClock.elapsedRealtime() - workerStartedAt));

                if (activityDestroyed || activityGeneration != HOST_ACTIVITY_GENERATION.get()) return;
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
                String localUrl;
                synchronized (HOST_SESSION_LOCK) {
                    if (activityDestroyed || activityGeneration != HOST_ACTIVITY_GENERATION.get()) return;
                    String sessionToken = ensureHostSessionTokenLocked();
                    PyObject result = host.callAttr(
                            "start", preparedWebRoot.getAbsolutePath(), REQUESTED_SERVER_PORT, sessionToken
                    );
                    try {
                        localUrl = validateLocalServerUrl(result.toString());
                    } catch (Throwable invalidLocalUrl) {
                        // A host that returned an invalid endpoint must not be
                        // left serving after the Activity rejects its address.
                        try {
                            host.callAttr("stop");
                        } catch (Throwable stopError) {
                            invalidLocalUrl.addSuppressed(stopError);
                        }
                        throw invalidLocalUrl;
                    }
                    appUrl = localUrl;
                }
                Log.i(TAG, "startup:python-host-start complete elapsedMs="
                        + (SystemClock.elapsedRealtime() - hostStartedAt));
                hostStarted = true;
                Log.i(TAG, "startup:host-ready url=" + localUrl
                        + " totalElapsedMs=" + (SystemClock.elapsedRealtime() - workerStartedAt));
                if (activityDestroyed || activityGeneration != HOST_ACTIVITY_GENERATION.get()) {
                    if (!activityChangingConfiguration) {
                        stopEmbeddedHostAsync();
                    }
                    return;
                }

                runOnUiThread(() -> {
                    if (activityDestroyed || activityGeneration != HOST_ACTIVITY_GENERATION.get()
                            || isFinishing() || isDestroyed() || rootView == null) {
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
                        initialWebView.loadUrl(appUrl);
                        Log.i(TAG, "startup:webview-load requested url=" + appUrl);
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
                    if (activityDestroyed || activityGeneration != HOST_ACTIVITY_GENERATION.get()
                            || isFinishing() || isDestroyed()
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

    private File prepareVersionedWebAssets() throws Exception {
        File versionsRoot = new File(getFilesDir(), "pychess-web-versions");
        if (!versionsRoot.isDirectory() && !versionsRoot.mkdirs()) {
            throw new IllegalStateException("Cannot create " + versionsRoot);
        }

        File[] previousStages = versionsRoot.listFiles();
        if (previousStages == null) {
            throw new IllegalStateException("Cannot inspect " + versionsRoot);
        }
        for (File previousStage : previousStages) {
            if (previousStage.getName().startsWith(".stage-")
                    && !deleteRecursively(previousStage)) {
                throw new IllegalStateException("Cannot remove abandoned asset staging directory "
                        + previousStage);
            }
        }

        File staging = new File(
                versionsRoot,
                ".stage-" + activityGeneration + "-" + System.nanoTime()
        );
        if (!staging.mkdir()) {
            throw new IllegalStateException("Cannot create staging directory " + staging);
        }

        try {
            MessageDigest assetDigest = MessageDigest.getInstance("SHA-256");
            copyAssetDirectory("www", staging, "", assetDigest);
            String expectedDigest = toHex(assetDigest.digest());
            String stagedDigest = digestDirectory(staging, "");
            if (!expectedDigest.equals(stagedDigest)) {
                throw new IllegalStateException("Staged Android web assets failed SHA-256 verification");
            }

            if (!new File(staging, "index.html").isFile()
                    || !new File(staging, "app.js").isFile()
                    || !new File(staging, "style.css").isFile()) {
                throw new IllegalStateException("Staged Android web assets are incomplete");
            }

            File published = new File(versionsRoot, "pychess-web-" + expectedDigest);
            if (published.exists()) {
                if (!published.isDirectory()
                        || !expectedDigest.equals(digestDirectory(published, ""))) {
                    throw new IllegalStateException("Existing immutable web asset version is corrupt");
                }
                if (!deleteRecursively(staging)) {
                    throw new IllegalStateException("Cannot remove redundant web asset staging directory");
                }
                return published;
            }

            // Os.rename maps to the same-filesystem POSIX rename operation:
            // the completed directory appears under its published name atomically.
            try {
                Os.rename(staging.getAbsolutePath(), published.getAbsolutePath());
            } catch (ErrnoException renameError) {
                if (published.isDirectory()
                        && expectedDigest.equals(digestDirectory(published, ""))) {
                    if (!deleteRecursively(staging)) {
                        throw new IllegalStateException("Cannot remove raced web asset staging directory");
                    }
                    return published;
                }
                throw new IllegalStateException(
                        "Cannot atomically publish web asset version " + published,
                        renameError
                );
            }
            if (!expectedDigest.equals(digestDirectory(published, ""))) {
                throw new IllegalStateException("Published Android web assets failed SHA-256 verification");
            }
            return published;
        } finally {
            if (staging.exists() && !deleteRecursively(staging)) {
                Log.w(TAG, "startup:could not remove abandoned staging directory=" + staging);
            }
        }
    }

    private void copyAssetDirectory(
            String assetPath,
            File destination,
            String relativePath,
            MessageDigest aggregateDigest
    ) throws Exception {
        String[] children = getAssets().list(assetPath);
        if (children != null && children.length > 0) {
            if (!destination.exists() && !destination.mkdirs()) {
                throw new IllegalStateException("Cannot create " + destination);
            }
            Arrays.sort(children);
            for (String child : children) {
                String childRelativePath = relativePath.isEmpty()
                        ? child : relativePath + "/" + child;
                copyAssetDirectory(
                        assetPath + "/" + child,
                        new File(destination, child),
                        childRelativePath,
                        aggregateDigest
                );
            }
            return;
        }

        File parent = destination.getParentFile();
        if (parent != null && !parent.exists() && !parent.mkdirs()) {
            throw new IllegalStateException("Cannot create " + parent);
        }
        MessageDigest fileDigest = MessageDigest.getInstance("SHA-256");
        try (InputStream input = getAssets().open(assetPath);
             FileOutputStream output = new FileOutputStream(destination)) {
            byte[] buffer = new byte[8192];
            int count;
            while ((count = input.read(buffer)) != -1) {
                output.write(buffer, 0, count);
                fileDigest.update(buffer, 0, count);
            }
            output.getFD().sync();
        }
        updateAssetManifest(aggregateDigest, relativePath, fileDigest.digest());
    }

    private static String digestDirectory(File root, String relativePath) throws Exception {
        MessageDigest aggregate = MessageDigest.getInstance("SHA-256");
        updateDirectoryDigest(aggregate, root, relativePath);
        return toHex(aggregate.digest());
    }

    private static void updateDirectoryDigest(
            MessageDigest aggregate,
            File current,
            String relativePath
    ) throws Exception {
        File[] children = current.listFiles();
        if (children == null) {
            throw new IllegalStateException("Cannot read staged web asset directory " + current);
        }
        Arrays.sort(children, (left, right) -> left.getName().compareTo(right.getName()));
        for (File child : children) {
            String childRelativePath = relativePath.isEmpty()
                    ? child.getName() : relativePath + "/" + child.getName();
            if (child.isDirectory()) {
                updateDirectoryDigest(aggregate, child, childRelativePath);
            } else if (child.isFile()) {
                MessageDigest fileDigest = MessageDigest.getInstance("SHA-256");
                try (InputStream input = new FileInputStream(child)) {
                    byte[] buffer = new byte[8192];
                    int count;
                    while ((count = input.read(buffer)) != -1) {
                        fileDigest.update(buffer, 0, count);
                    }
                }
                updateAssetManifest(aggregate, childRelativePath, fileDigest.digest());
            } else {
                throw new IllegalStateException("Unsupported staged web asset entry " + child);
            }
        }
    }

    private static void updateAssetManifest(
            MessageDigest aggregate,
            String relativePath,
            byte[] fileDigest
    ) {
        aggregate.update(relativePath.getBytes(StandardCharsets.UTF_8));
        aggregate.update((byte) 0);
        aggregate.update(fileDigest);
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

    private static boolean deleteRecursively(File target) {
        if (!target.exists()) return true;
        if (target.isDirectory()) {
            File[] children = target.listFiles();
            if (children == null) return false;
            for (File child : children) {
                if (!deleteRecursively(child)) return false;
            }
        }
        return target.delete();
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
    protected void onPause() {
        super.onPause();
        WebView activeWebView = webView;
        if (activeWebView != null && !activityDestroyed) {
            // Pause WebView-owned work while the Activity is not visible. The
            // embedded HTTP host and engine session remain alive across a
            // foreground/background transition.
            activeWebView.onPause();
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        WebView activeWebView = webView;
        if (activeWebView != null
                && !activityDestroyed
                && !isFinishing()
                && !isDestroyed()) {
            activeWebView.onResume();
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
