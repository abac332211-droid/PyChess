# Android release gate

## Current status: APK build/upload verified; emulator acceptance pending

The Android project now exists in this repository. The dedicated workflow
`.github/workflows/android-apk.yml` successfully built both the debug APK and
the Android test APK, calculated the APK checksum, and uploaded the installable
debug APK artifact on commit `fa89682cfa4451303544db22bf29a092268b3437`.

The same run did **not** complete instrumentation. The Linux hosted runner had
no hardware CPU accelerator; the emulator was launched with `-accel off` and
exited with:

```text
Software CPU emulation (-accel off) is not supported.
A hardware CPU accelerator is required
(or set ANDROID_I_WANT_MY_TCG=yes to force TCG software emulation).
```

This is an emulator-host configuration failure before the Android test process
started. It is not evidence that the application instrumentation assertions
failed. The workflow now explicitly opts into the documented TCG software
fallback and increases emulator boot allowance. A new green Android workflow
run is still required before marking emulator acceptance complete.

## Verified debug artifact

- Workflow: [Android APK and emulator validation](../.github/workflows/android-apk.yml)
- Failing emulator run with successful APK build/upload:
  [Actions run #16](https://github.com/abac332211-droid/PyChess/actions/runs/48258176482)
- Artifact: `pychess-android-debug-8f868a978dcd4ba9617a136ebccf985d0db5b941`
- Artifact ZIP SHA-256:
  `8c5b41d7314ba4ab163d656a0b15c802654eaca2bd27c1a538ec3e8673a95a60`
- APK SHA-256 (verified against the artifact's `SHA256SUMS.txt`):
  `b09217c61987237e683433a2ff4dd820d353d2ee914856d0c8bab9af2940c557`
- APK size: 47,206,795 bytes.
- Package configuration in source: application ID `org.pychess.educational`,
  debug suffix `.debug`, min SDK 24, target SDK 35, version
  `0.1.0-alpha.1-debug`, ABIs `arm64-v8a`, `armeabi-v7a`, and `x86_64`.

The APK is an installable **debug/experimental package**, not a release-signed
stable build. Its existence proves that Gradle packaging completed; it does
not prove successful installation, app startup, embedded-engine operation,
or real-device compatibility.

## Required before Android acceptance

1. Run the emulator instrumentation workflow successfully on the exact PR
   head after the TCG fallback change.
2. Confirm that the test launches the WebView, loads the local health endpoint,
   and receives the expected legal move count and completed depth-1 analysis
   from the embedded engine.
3. Retain the instrumentation XML/HTML reports and exact source/merge/checkout
   SHAs with the APK artifact.
4. Install and exercise the debug APK on at least one physical Android device;
   emulator success alone does not establish device compatibility.
5. Before a stable release, produce a release variant with documented signing
   provenance, versioning, ABI coverage, and artifact SHA-256.

A successful Python-only workflow is not Android build or instrumentation
evidence. A successful APK build is not, by itself, an Android release
approval. Keep Android acceptance pending until the emulator gate and the
required device/release checks above are complete.
