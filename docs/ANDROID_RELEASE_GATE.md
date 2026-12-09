# Android release gate

## Current status: APK build/upload verified; emulator acceptance pending

The Android project embeds the existing Python UCI engine through Chaquopy and
hosts the Arabic WebView interface on loopback. The APK is built for direct
installation as an experimental debug package; it is not a release-signed
stable build.

The latest verified APK was built from commit
`62f4770c149c643840f578c0a332476b32c94215` by Android workflow run #17.
The build, checksum calculation and upload steps all succeeded. The matching
pull-request workflow run #18 also reached the instrumentation step.

The earlier runs #15 and #16 failed before test execution because the hosted
Linux runner could not boot the emulator: its ADB device never appeared and
the action timed out waiting for `sys.boot_completed`. The workflow now
explicitly allows TCG software CPU emulation and extends the boot allowance.
At the time of this update, the new instrumentation runs have not yet
reported a completed result. This is not evidence that the Android assertions
passed or failed.

## Verified debug artifact

- Workflow: [Android APK and emulator validation](../.github/workflows/android-apk.yml)
- Push build/test run: [Actions run #17](https://github.com/abac332211-droid/PyChess/actions/runs/48260697952)
- Pull-request build/test run: [Actions run #18](https://github.com/abac332211-droid/PyChess/actions/runs/48260709674)
- Artifact: `pychess-android-debug-62f4770c149c643840f578c0a332476b32c94215`
- Artifact ZIP SHA-256: `d29c1ca2d6968ae2717002ab6777dbaa0b735d4221bc4e24ce0ce23faf6f1366`
- APK SHA-256: `d0cff8f61bbc634e26a72bd41afc56a0cb126f52b6d758ed3ccfaa44fd792528`
- APK size: 47,206,803 bytes.
- Package ID for this debug build: `org.pychess.educational.debug`
- Version: `0.1.0-alpha.1-debug`; min SDK 24; target SDK 35.
- ABIs: `arm64-v8a`, `armeabi-v7a`, and `x86_64`.

The APK SHA-256 above was independently recomputed from the APK extracted
from the downloaded GitHub artifact and matched the artifact's
`SHA256SUMS.txt`. The artifact ZIP digest was also checked against GitHub's
artifact metadata.

The successful Gradle build proves packaging completed. It does not prove
successful installation, app startup, embedded-engine operation, emulator
instrumentation, or physical-device compatibility.

## Required before Android acceptance

1. Complete the Android emulator instrumentation on the exact reviewed PR
   head and retain its test reports.
2. Confirm that the test launches the WebView, loads `/api/health`, and
   receives the expected legal-move count and completed depth-1 analysis
   from the embedded engine.
3. Retain exact source, PR head, merge/checkout SHAs, APK checksum, and test
   reports as release evidence.
4. Install and exercise the debug APK on at least one physical Android device;
   emulator success alone does not establish device compatibility.
5. Before stable release, produce a release variant with documented signing
   provenance, versioning, ABI coverage, and artifact SHA-256.

A successful Python-only workflow is not Android instrumentation evidence.
A successful APK build is not release approval. Keep Android acceptance
pending until emulator instrumentation, physical-device coverage, and the
separately reviewed release process are complete.
