# Android release gate

## Current status: APK build/upload verified; renderer recovery and emulator/physical-device acceptance pending

The previous API 35 TCG-runner smoke test recorded a WebView renderer
`SIGTRAP`; Chromium then terminated the host Activity because the app did not
handle `WebViewClient.onRenderProcessGone`. The Android host now removes and
destroys a failed WebView, retries once with a fresh renderer, and exposes a
clear failure state after a second renderer failure. The CI emulator now uses
a larger Pixel 6 profile with 4 GiB RAM and four virtual CPUs. These changes
must pass instrumentation on the exact candidate SHA before the emulator gate
can be considered closed.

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
