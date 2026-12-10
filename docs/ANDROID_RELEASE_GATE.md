# Android release gate

## Current status: Android acceptance blocked — instrumentation process crashed on exact PR head

Latest verified run: [Actions run 48494967188](https://github.com/abac332211-droid/PyChess/actions/runs/48494967188), PR head `525448e43673bb3d82a2f7f9f7d3b8afa183c55f`.

- Embedded Android web-asset parity: passed.
- Debug APK and Android test APK build: passed.
- APK checksum and artifact upload: passed.
- Emulator boot, device detection, Android 15/API 35 identity, and WebView provider detection: passed.
- Installation of both APKs: passed.
- Instrumentation: **failed**. AndroidJUnitRunner returned `INSTRUMENTATION_RESULT: shortMsg=Process crashed.`; no non-zero test count or successful test report was produced.
- Test-report artifact: [16379190125](https://github.com/abac332211-droid/PyChess/actions/runs/48494967188/artifacts/16379190125), ZIP SHA-256 `a29fb5423535c94287a03a343aeb79a0b28c63113b740ab75a570fcf001ecc1a`.

This is no longer merely an emulator boot or Package Manager readiness failure: the app and test APK installed, then the instrumentation process crashed. The available log excerpt does not establish whether the crash originated in the test runner, Android test process, app startup, WebView, or embedded engine. Diagnose from the uploaded report/logcat and do not classify it as an application defect until the crash cause is isolated. No Android runtime acceptance is claimed.

The unified integration candidate carries the Java WebView host, embedded
Python UCI engine, loopback-only network policy, bounded renderer recovery,
and an instrumentation test that deliberately terminates the WebView renderer,
verifies one replacement WebView, then confirms a second renderer failure is
reported without another retry.

An earlier candidate run built and uploaded the APK and test APK, but
instrumentation failed before any test started. The install log reported
`Can't find service: package`; the report recorded zero tests. This is not
evidence that the application passed or failed at runtime. The workflow now
waits for Android boot completion and successful Package Manager readiness
before invoking instrumentation, and exits explicitly if the service never
becomes available. A fresh run on the exact integrated head is still required.

A separate older #9 attempt did reach its instrumentation test and reported
two renderer exits during initial page startup, before the test's deliberate
renderer-termination checks. That signal is not erased by the later
Package-Manager startup failure; the unified candidate must demonstrate that
the WebView startup path now passes on an exact-head run.

The Android project embeds the Python UCI engine through Chaquopy and hosts
the Arabic WebView interface on loopback. CI compares the packaged
`assets/www` files byte-for-byte with the PWA files. The APK remains an
experimental debug package, not a release-signed stable build. Physical-device
testing and stable-release signing remain separate gates.

## Prior debug artifact (historical; not evidence for this integration candidate)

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

The artifact metadata below belongs to an earlier #14 workflow run, not to
the unified integration candidate. Its checksum is historical packaging
evidence only; it does not close the current emulator or physical-device gate.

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
