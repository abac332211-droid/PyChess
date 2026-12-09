# Android release gate

## Current status: Android emulator instrumentation failed; lifecycle cleanup and bounded renderer recovery are being hardened

The API 35 TCG-runner report for candidate
`091754e3a14d044dd0d2b3dbd15b5a52b1494f80` is available. APK and
Android-test APK assembly, checksum calculation, and artifact upload passed.
The embedded Python host and loopback health endpoint started, but the
instrumentation test did not observe a completed WebView page load within its
300-second deadline. The report records one renderer restart, a renderer
`SIGTRAP` in the emulator's `libmonochrome_64.so`, and no Activity-process
fatal exception. A second renderer-crash notification occurred during test
teardown, alongside a warning that the WebView was destroyed while still
attached to its parent. The report does not establish successful renderer
recovery or identify the root cause of the Chromium `SIGTRAP`.

The current remediation detaches every WebView before destruction, guards
startup callbacks against a destroyed Activity, stops the embedded server once,
and bounds renderer recovery with a visible timeout. Instrumentation also
checks WebView detachment during Activity teardown and records the emulator's
WebView provider version. These changes remain unverified until CI runs on the
new exact head.

The Android project embeds the existing Python UCI engine through Chaquopy and
hosts the Arabic WebView interface on loopback. The APK is an experimental
debug package, not a release-signed stable build.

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
