# PyChess for Android

## Architecture

The Android application is a native APK/AAB shell around the existing PyChess interface and engine:

- Kotlin `MainActivity` manages Android lifecycle, splash/startup state and a restricted WebView.
- Existing `web/index.html`, `web/app.js` and `web/style.css` are copied from the repository during Gradle build and packaged in the app.
- Chaquopy embeds CPython 3.12 and the existing `pychess_engine` and `educational_arrows` Python packages. The phone does not need Python, a browser app, or a separately installed engine.
- A local Python `ThreadingHTTPServer` listens only on `127.0.0.1:18765`; WebView sends API requests to this loopback service. The service is not exposed on the LAN.
- Desktop/server runs retain the existing subprocess UCI transport. Android uses a thread-backed, text-pipe-compatible adapter to call the same `pychess_engine.uci.uci_loop` in-process. It retains the current UCI command flow, MultiPV, analysis, move generation and generation-based cancellation.
- The mobile UCI table is configured to 16 MB to reduce memory use. The search runs on one worker thread.
- Syzygy tablebase lookup is disabled by default in this Android test build. No real `.rtbw` or `.rtbz` corpus is bundled, and fake-reader unit tests are not evidence of real tablebase accuracy on a device.
- The current FEN, mode and last move are saved in WebView local storage and restored after WebView reload/process recreation.
- External navigation is blocked. File/content access is disabled. HTTP cleartext is permitted only for loopback hosts.

## Version and device compatibility

| Item | Value |
|---|---|
| App name | PyChess |
| Application ID | `org.abac332211.pychess` |
| Version | `0.1.0` (versionCode 1) |
| Minimum Android | Android 7.0 / API 24 |
| Compile / target SDK | API 36 |
| Embedded Python | CPython 3.12 |
| Chaquopy | 17.2.0 |
| Android Gradle Plugin | 8.13.2 |
| Kotlin Gradle Plugin | 2.3.10 |
| Gradle | 8.13 |
| Packaged ABIs | `arm64-v8a`, `x86_64` |

Python 3.12 uses 64-bit ABIs in Chaquopy 17.2. The produced APK contains both listed ABIs; Google Play can generate device-specific APKs from the AAB.

## Permissions and offline operation

The manifest requests only `android.permission.INTERNET`. Android uses this permission for the app's local loopback TCP connection between WebView and the bundled Python service. The server binds to `127.0.0.1`, checks Host/Origin and has no public/LAN listening interface. The WebView blocks external URL navigation. The app has no remote API endpoint.

No storage, camera, microphone, location, contacts or network-state permission is requested. The core chess rules, play and analysis are handled locally; CI instrumentation also disables Wi-Fi and mobile data while exercising a real move and analysis.


## Syzygy tablebases

The v0.1.0 Android test build does not package Syzygy tablebase files. The embedded engine starts with an empty `SyzygyPath`, so tablebase probing remains inactive unless a future build deliberately provides a validated corpus. No claim is made that WDL/DTZ results have been cross-checked against real `.rtbw/.rtbz` files on Android. Real-corpus validation, storage size/licensing, device memory impact, and fallback behavior must be completed before enabling this feature in a stable release.


## Build locally

Requirements: JDK 17 (Java and Kotlin bytecode target 17), Android SDK Platform 36 and Build Tools 36.0.0, Android command-line tools, Gradle 8.13, and Python 3.12 on PATH.

From the repository root:

```bash
gradle -p android --version
gradle -p android :app:assembleDebug
gradle -p android :app:assembleRelease
gradle -p android :app:bundleRelease
```

The Gradle task syncs the repository's `web/` files into the Android assets bundle. Python source is included directly from the repository root. No extra pip packages or external chess engines are installed into the app.

## Install, update and uninstall

1. Download and unzip the GitHub Actions artifact named **PyChess-Android-APK**.
2. Transfer `PyChess-v0.1.0-test.apk` to the Android phone and open it. Android may ask you to allow installation from the browser or file manager used to open the APK.
3. Confirm installation and launch **PyChess**. The bundled local engine starts automatically; no web browser, remote server or Python setup is required.
4. To update, install the new APK over the existing app only when both builds have the same signing certificate. A CI test-signed build may use a runner-generated key; if Android reports a signature mismatch, uninstall the older test copy and install the new one. Uninstalling deletes the locally saved game.
5. To uninstall, open Android Settings → Apps → PyChess → Uninstall.

## Signing and Google Play

The workflow supports a persistent distribution/upload key through these GitHub Actions repository secrets:

- `PYCHESS_UPLOAD_KEYSTORE_BASE64`: Base64-encoded JKS or PKCS12 keystore.
- `PYCHESS_UPLOAD_STORE_PASSWORD`
- `PYCHESS_UPLOAD_KEY_ALIAS`
- `PYCHESS_UPLOAD_KEY_PASSWORD`

When all four values are configured, CI decodes the keystore to the runner's temporary directory and signs the release APK/AAB with it. Do not commit keystores or passwords to the repository.

Without those secrets, CI signs the outputs with the Android debug/test key generated on that runner. This is sufficient for emulator installation and local trial, but it is **not a production Google Play signing identity** and is not stable across independent CI runs. Configure a persistent upload key before publishing or issuing durable updates. Google Play App Signing should be enabled when creating the Play Console app.

## CI validation and artifacts

The `.github/workflows/android-app.yml` workflow:

1. Runs the existing Python engine/server suite and self-tests.
2. Builds the debug APK, release APK and release AAB.
3. Verifies APK and AAB signatures and creates SHA-256 manifests.
4. Runs Android instrumentation tests on an API 36 x86_64 emulator with Wi-Fi and mobile data disabled.
5. Installs and launches the same release APK delivered as the downloadable artifact.

The emulator test opens the board, taps e2-e4 with Android touch events against the embedded Python UCI engine, checks the engine reply, reloads/restores the game, verifies teaching MultiPV/arrows, and verifies that reset prevents stale analysis results from returning. Build/tool versions and emulator logs are included in the validation report.

This is emulator evidence, not a physical-device test. A physical Android phone is not available in this execution environment; test on a real device before considering hardware compatibility fully verified. CI artifacts include SHA-256 manifests and are retained for 90 days.
