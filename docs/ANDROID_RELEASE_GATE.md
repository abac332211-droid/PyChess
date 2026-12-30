## Current verified state — 30 December 2026

`main` is at commit `53fb49728cefa907a86299952dbad90ae2986855`, tree `b9f5c1f59ba028eedd4d9906160cf81ddb57977e`. The complete current tree is the tree tested at PR #93's exact head `ed109d9c94aaeebefc490c52042fe0d776a22b1d`; it is not the earlier PR #88 tree.

PR #88 introduced main-frame failure reporting, stale `onPageFinished` callback protection, same-URL retry, and bounded WebView renderer recovery. Its tested tree `d68e46cdd189662901c43619e4b7ab0e08d8710f` is historical. PRs #92 and #93 subsequently changed Android source and tests, so the old statement that the complete current `main` tree equals the PR #88 tree is superseded.

PR #92 merged as `2ddcb996d50e5b68df445d9b60c64e0e7587829d` from tested head `76c3f02c47b67531ef40e7a6341d87a9c3fad13e`. It adds a per-process session token for Android loopback API routes, denies unauthenticated API access, gates WebView API requests until token injection, restricts the authenticated fetch helper to same-origin `/api/` requests, and protects host lifecycle ownership from stale Activities. Its Python/browser run [52747751476](https://github.com/abac332211-droid/PyChess/actions/runs/52747751476) and Android run [52747751547](https://github.com/abac332211-droid/PyChess/actions/runs/52747751547) succeeded on that exact PR head.

PR #93 merged as `53fb49728cefa907a86299952dbad90ae2986855` from tested head `ed109d9c94aaeebefc490c52042fe0d776a22b1d`. Its tree `b9f5c1f59ba028eedd4d9906160cf81ddb57977e` matches the current complete `main` tree. PR #93 keeps renderer-recovery status/progress overlays above the replacement WebView, adds actual Syzygy fixture coverage for root and MultiPV/leaf paths, and restores/validates human and engine draw-claim lifecycle behavior. AND-STOP-01 remained outside scope.

The exact PR #93 head passed the four required checks. The Python/browser workflow is [run 52769242853](https://github.com/abac332211-droid/PyChess/actions/runs/52769242853); the Android workflow is [run 52769242797](https://github.com/abac332211-droid/PyChess/actions/runs/52769242797). Android run 52769242797 passed on attempt 2 and its instrumentation result was `OK (1 test)`. Attempt 1 failed before instrumentation: its log records repeated `adb: device offline`, then `Can't find service: package` during APK installation. The failed attempt is an emulator/service startup failure; it is not evidence of an app-level regression.

The current instrumentation checks renderer-recovery feedback visibility, z-order above the replacement WebView, and non-clickability of the status/progress views. It does not dispatch a real touch gesture, so it does not prove non-interception of actual taps. This remains emulator evidence only, not physical-device validation.

The PR #88 exact-head checks remain evidence for that historical PR head only. PR #93's matching tested tree, rather than the old PR #88 tree, is the current source-tree evidence. None of these results proves compatibility on every physical Android device, a release-signed stable APK, or recovery from every possible non-cooperative embedded UCI worker; those remain separate release gates.


## Artifact provenance — PR #93 exact tested head

The following artifacts belong to Android run [52769242797](https://github.com/abac332211-droid/PyChess/actions/runs/52769242797) and Browser/Python run [52769242853](https://github.com/abac332211-droid/PyChess/actions/runs/52769242853), both for tested head `ed109d9c94aaeebefc490c52042fe0d776a22b1d`.

- Browser evidence archive: artifact ID `18248623908`; size 1,207,950 bytes; GitHub artifact SHA-256 `3d5509a6989310a929e93362b5ca433d971a5d58b5caf71a72563fc1fbf62e06`. The retained inspection report records a valid ZIP with 15 entries and matching hashes for the four entries listed in `SHA256SUMS`.
- Final Android instrumentation reports: artifact ID `18254625392`; size 1,368 bytes; GitHub artifact SHA-256 `c7f8f20f601680b1a4cb59c261ebe24dc586fcc9efb90af52b59317cb867a8d0`. The retained inspection report records valid ZIP contents, `instrumentation.log` and `runner.log`, both ending in `OK (1 test)`. This is the final attempt-2 report, not the earlier attempt-1 report artifact.
- Installable debug APK artifact archive: artifact ID `18252972241`; size 31,693,544 bytes; GitHub artifact SHA-256 `3fd2bc907a4c24d5cacdac3fb41ffa1b58e39df4d1ddc89a27ec4291e2056cf4`. This digest identifies the uploaded artifact ZIP, not the APK file extracted from it.

The artifact IDs, sizes, digests, run associations and non-expired status were rechecked against GitHub Actions artifact metadata. The retained inspection report additionally records local archive integrity checks for the Browser and Android-report ZIPs. **The APK itself was not downloaded and independently re-hashed in that inspection; its internal APK SHA-256 and any internal `SHA256SUMS.txt` match remain NOT TESTED.** Do not present the artifact ZIP digest as the APK digest. All three artifacts are historical evidence for PR #93's tested head, not artifacts produced by this documentation PR.

---

# Android release gate

## Current verified state — 14 December 2026

Emulator instrumentation passed in [workflow run #337](https://github.com/abac332211-droid/PyChess/actions/runs/49384564675) (run ID `49384564675`). The run was triggered for PR #31 at head `46158b2090f81fbdc567515340535adaa8b28d86`; PR #31 changes only the development-roadmap document relative to `main` at `90a580c75a6b69dc99309e5f1e6ecf76ac7ffa2a`. The application source tree exercised by this run is therefore the same application source tree as that `main` baseline.

The job built the debug APK and instrumentation APK, passed the native-library 16 KiB alignment check, installed both packages, and ran `MainActivitySmokeTest.launchesArabicBoardAndRunsEmbeddedEngine`. The captured AndroidJUnitRunner log ends with `OK (1 test)`. The test checks Activity startup, the embedded Python host and loopback health endpoint, the Arabic WebView, and real engine/API analysis.

This closes the emulator-instrumentation requirement for the application source tree identified above. It does **not** establish physical-device compatibility, prove recovery from a deliberately non-cooperative embedded UCI thread, provide independent human approval, or create a release-signed stable APK. The stable Android release remains blocked on those separate gates and the remaining chess/search limitations.

The failure history below is an archived chronology from before run #337. Statements that an exact-head emulator pass was still required are superseded by the successful run above; physical-device testing and release signing remain outstanding.

## Historical pre-run status (superseded by successful run #337)

Latest completed exact-head run: [Actions run 48498776983](https://github.com/abac332211-droid/PyChess/actions/runs/48498776983), PR head `687b8cd2bd1de975794b17e7da671f39d3eeb3c0`, merge ref `5a463302b65124b79fefc9ba57c51aeb92970de7`.

- Embedded Android web-asset parity: passed.
- Debug APK and Android test APK build: passed.
- APK checksum and artifact upload: passed.
- Emulator boot, Android 15/API 35 identity, WebView provider detection, and Package Manager readiness: passed.
- Installation of both application and instrumentation APKs: passed.
- Instrumentation: **failed**. AndroidJUnitRunner returned `INSTRUMENTATION_RESULT: shortMsg=Process crashed.` followed by `INSTRUMENTATION_CODE: 0`. The wrapper correctly rejected this result because no non-zero successful test count was present.
- Debug APK artifact: [16380455524](https://github.com/abac332211-droid/PyChess/actions/runs/48498776983/artifacts/16380455524), SHA-256 `f051364197fc82915b102618fe3bc6138885eabb8450913aaafc6dbe35fb0fbb`.
- Instrumentation report artifact: [16381435369](https://github.com/abac332211-droid/PyChess/actions/runs/48498776983/artifacts/16381435369), ZIP SHA-256 `5132d4ca95a7abd38bf633f3d252fa2d63ca6ee0d9ee141946d62c5e0463ce9f`, size 1,047 bytes.

The report from run 48498776983 does not contain Android `logcat`, process-state dumps, or process exit history. The available output proves that Android reported an instrumentation process crash, but does not identify whether the failure originated in the instrumentation runner, Android test process, application startup, WebView, or embedded Python engine. Do not assign an application-level cause without that evidence.

The instrumentation script has now been updated on the PR branch to clear logcat immediately before the test and, on any non-zero exit or fail-closed instrumentation result, upload:
- `failure-logcat.log`: the recent Android log buffers in threadtime format.
- `failure-device-state.log`: emulator identity, ADB state, relevant processes, activity process state, package process exit history, package state, and WebView provider state.

These files are collected by the existing `always()` report-upload step. This is diagnostic instrumentation only; it does not weaken the non-zero-test acceptance gate or infer a cause.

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
becomes available. At the time of this historical snapshot, a fresh exact-head
run was still required; run #337 recorded above subsequently satisfied the
emulator-instrumentation requirement for the same application source tree.

A separate older #9 attempt did reach its instrumentation test and reported
two renderer exits during initial page startup, before the test's deliberate
renderer-termination checks. That signal is not erased by the later
Package-Manager startup failure. The subsequent exact-source-tree run #337,
recorded above, passed the WebView startup and embedded-engine smoke test;
the same instrumentation test also terminated the WebView renderer twice,
verified one replacement WebView, and confirmed that a second renderer exit
reached the bounded failure state without another retry. This renderer-recovery
path is therefore covered on the API 30 emulator; physical-device validation
and the deliberately non-cooperative embedded UCI worker remain separate gates.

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


## Instrumentation startup diagnosis — 10 December 2026

The exact-head run [48526485695](https://github.com/abac332211-droid/PyChess/actions/runs/48526485695) built and installed both APKs, but Android killed the target process with `reason=6 (ANR)` and `description=bg anr: ... failed to complete startup state=empty`. The log shows AndroidJUnitRunner entering its default `TestRequestBuilder` class-path scan immediately before the process was killed. At the same time, emulator CPU pressure reached approximately 98–99%, and several unrelated system processes also recorded startup ANRs. The app Activity's `PyChessStartup` lifecycle logs and any test-start event were absent, so this run does not demonstrate that `MainActivity.onCreate`, Chaquopy startup, WebView initialization, or the engine caused the delay.

The instrumentation wrapper now selects `org.pychess.educational.MainActivitySmokeTest` explicitly with AndroidJUnitRunner's `-e class` argument. This bypasses broad class-path test discovery while retaining the same end-to-end test assertions: Activity launch, embedded Python host readiness, loopback health endpoint, loaded Arabic WebView, depth-1 engine analysis, and bounded renderer recovery. The failure collector additionally records `dumpsys activity lastanr`, `data_app_anr` DropBox entries, and application memory state.

This is a test-startup/hosted-emulator mitigation based on observed logs, not a claim that Android runtime acceptance has passed. This pre-run requirement was subsequently satisfied by run #337 recorded above; physical-device testing and release signing remain separate gates.


## Hosted-emulator system-service failure and optimized retry — 10 December 2026

The exact-head Android run [48577859323](https://github.com/abac332211-droid/PyChess/actions/runs/48577859323) built both APKs and passed embedded web-asset parity, but failed before installation. The uploaded logcat shows that this was not an application crash: the Android 15 / API 35 Google APIs emulator was running without KVM hardware acceleration (TCG). Core services repeatedly hit startup ANRs under severe emulator CPU pressure (99% total CPU in the recorded interval). In particular, the Network Stack's Tethering service exceeded its startup deadline, was killed, and then Android's `system_server` terminated after reporting the resulting lost Network Stack. Package Manager and Activity Manager were consequently unavailable when APK installation began.

The workflow is being moved to the resource-optimized Google Android Test Device (ATD) image at API 30, using its x86 system image and the app's Python 3.11 x86 runtime. Chaquopy supports x86 for Python 3.11; this adds x86 to the debug/release ABI package set. The readiness gate now requires four consecutive successful responses from Package Manager and Activity Manager, including a real Package Manager package query and an Activity Manager user query, before installation. This prevents the prior false-positive readiness check.

This is a CI emulator stability adjustment. It does not change the app's Android minimum API (24), target API (35), or runtime engine. The later run #337 recorded above produced a non-zero successful instrumentation result on the same application source tree. Physical-device validation and release signing remain separate gates.


## Native-library 16 KiB audit — 12 December 2026

A static audit of the PR #23 debug APK artifact from Android run [48944118047](https://github.com/abac332211-droid/PyChess/actions/runs/48944118047) was performed on the extracted APK with ELF program-header inspection. The APK SHA-256 was `77a0fc8f123479f39cc849e28576c2b8282e5825d9eb551177c611a42dffe2c1`.

- 84 packaged native `.so` entries were found.
- All 84 native-library payloads are stored (not deflated) at 16 KiB-aligned ZIP offsets.
- All 42 64-bit native libraries (arm64-v8a and x86_64, including Chaquopy bootstrap assets) have every ELF `PT_LOAD` segment aligned to at least `0x4000`, with file/virtual-address congruence verified.

The same check is being added to the Android CI build so future APKs fail closed if native-library ZIP alignment or 64-bit ELF load alignment regresses. This is a static artifact check only: it does not replace running the package on a real 16 KiB-page Android device, nor does it validate release signing.
