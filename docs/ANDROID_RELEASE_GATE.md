# Android release gate

## Current status: Android acceptance blocked; CI did not complete instrumentation

The latest #14 candidate head at the time of this record was
`76cc9c53c61cd88466f90f4185fd4c82e59b4bc8`. APK and Android-test APK
assembly, checksum calculation, and artifact upload passed. The emulator job
then failed before instrumentation could validate the application: Android
framework services were unavailable during emulator startup, including
`Can't find service: activity`. This is an emulator/runner failure, not
evidence that the application passed or failed at runtime.

The current source includes an instrumentation test that first verifies the
embedded app and engine, then deliberately terminates the WebView renderer,
checks replacement-WebView recovery, terminates the replacement renderer, and
asserts that recovery is bounded to one attempt. That test exists in the
source but has not yet completed successfully in CI.

A previous #9 emulator attempt reached the instrumentation test and recorded
two renderer exits during initial page startup, before the test's deliberate
renderer-termination checks. That is a separate, application-path failure
signal which remains unresolved. The successful APK build does not close it.

The Android project embeds the Python UCI engine through Chaquopy and hosts
the Arabic WebView interface on loopback. The Android web assets must remain
byte-identical to the PWA assets; the Android workflow now checks this parity.
The APK remains an experimental debug package, not a release-signed stable
build.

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
