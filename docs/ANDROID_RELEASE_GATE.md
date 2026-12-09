# Android release gate

## Current status: Python host lifecycle tests pass; Android emulator and physical-device acceptance blocked

The Android project embeds the existing Python UCI engine through Chaquopy and
hosts the Arabic WebView interface on loopback. The current APK is an
experimental debug package, not a release-signed stable build.

The latest APK available for direct installation was built from commit
`168fb7e072b41d72aa17f37f291c3f8e85cea895` by Android workflow run #39.
Build, checksum calculation and upload succeeded. The emulator instrumentation
step was cancelled when a newer pull-request head superseded that run; it did
not report a passing or failing application assertion. A fresh build on the
documentation-only successor commit `d1f89da51025caf1e620527e368f0ca9d53f734e`
is running as workflow #40.

## Latest verified debug artifact

- Workflow: [Android APK and emulator validation](../.github/workflows/android-apk.yml)
- Build/test run: [Actions run #39](https://github.com/abac332211-droid/PyChess/actions/runs/48267856999)
- Artifact: `pychess-android-debug-75f66001f08ad646978c6af15f2a65f92bd23698`
- Artifact ID: `16265734298`
- Artifact ZIP SHA-256: `2c22c9920057c7664409dc969661e846e9724d03f78ad5b4989a6a1a3c724691`
- APK SHA-256: `35ae73c06c077217394ce9ec5eeca10f6f1bbfa16211543c8e78497e0da8b3f6`
- APK size: 47,206,791 bytes.
- Package ID: `org.pychess.educational.debug`
- Version: `0.1.0-alpha.1-debug`; min SDK 24; target SDK 35.
- ABIs: `arm64-v8a`, `armeabi-v7a`, and `x86_64`.

The APK was extracted from the GitHub Actions artifact. Its SHA-256 was
recomputed independently and matched both the archived `SHA256SUMS.txt` and
the build manifest; `unzip -t` reported no archive errors.

The successful Gradle build proves packaging completed. It does not prove
successful installation, app startup, embedded-engine operation, emulator
instrumentation, or physical-device compatibility.

## Required before Android acceptance

1. Complete emulator instrumentation on the exact reviewed PR head and retain
   the reports, confirming WebView startup, `/api/health`, and a completed
   depth-1 analysis from the embedded UCI engine.
2. Install and exercise the debug APK on at least one physical Android device;
   emulator success alone does not establish device compatibility.
3. Before stable release, produce a release variant with documented signing
   provenance, versioning, ABI coverage, and artifact SHA-256.
4. Keep human review of the source and remaining chess-rule/search limitations
   separate from CI success.

A Python-only workflow is not Android instrumentation evidence. APK assembly is
not proof of successful application startup. Android release acceptance stays
blocked until emulator instrumentation, physical-device coverage, and the
separately reviewed release process are complete.

## Lifecycle remediation and the unresolved emulator crash — 9 December 2026

The development-review branch adds a session-ownership token to the Android activity/host boundary and serializes `android_host.stop()` with `start()` until the old listener socket is closed and the embedded engine is shut down. Python tests cover stale-Activity shutdown, concurrent restart on the same port, and the actual packaged `android/app/src/main/assets/www` directory. The three packaged web assets are byte-identical to their counterparts in `web/`.

These host tests passed in the Python 3.11 and 3.12 CI matrix on development-review head `f3af402a52d695ce0a6afe74a6dc1ab227061300`. They are not substitutes for Android instrumentation.

The previous Android instrumentation failure on [run 48272668647](https://github.com/abac332211-droid/PyChess/actions/runs/48272668647) has now been inspected from its uploaded report artifact and Logcat:

- APK assembly, checksum calculation and APK artifact upload passed.
- The instrumentation XML records one test, one failure and the message `Instrumentation run failed due to Process crashed`.
- Logcat identifies the crashed process as the Android WebView renderer (`com.google.android.webview:sandboxed_process1`, PID 4571), with `SIGTRAP` inside `libmonochrome_64.so`.
- Chromium then logs a fatal `crashpad_client_linux.cc(745)` message in the host app process, which itself terminates with `SIGTRAP`.
- The available native stack trace does not identify the underlying Chromium/WebView assertion or environmental trigger. This evidence does not implicate the Python chess engine, nor does it prove that the Android host lifecycle race caused the renderer crash.

**Release decision:** Android remains blocked. Re-run the dedicated emulator instrumentation workflow against the exact reviewed development-review commit, preserve the new Logcat/report artifact, and validate on a physical device. Release signing and release-variant provenance remain separate mandatory gates.