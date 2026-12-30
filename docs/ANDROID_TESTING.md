# PyChess Android test build

## Purpose

This is an experimental Android host for the existing Python chess engine and
the existing Arabic educational-arrows interface. It embeds Python with
Chaquopy and runs the UCI loop in-process; it does not rely on a desktop
Python executable or a network service.

## Build and evidence

The dedicated workflow is .github/workflows/android-apk.yml. It builds a debug
APK and an Android test APK, uploads the installable APK with its SHA-256, and
then runs `MainActivitySmokeTest` on an Android emulator. The test opens the real
WebView interface and checks the loopback health endpoint; verifies visible
HTTP 404 failure handling and stale-callback isolation; retries the same URL in
a fresh WebView; terminates the WebView renderer to verify one successful
replacement and a second termination that reaches the bounded failure state;
and exercises embedded-engine APIs, including selected-piece analysis at
requested depth 8, legal e2 pawn moves, and a depth-1 best-move request.

GitHub's hosted Linux runner may have no KVM device. In that case the workflow
sets ANDROID_I_WANT_MY_TCG=yes to explicitly allow the emulator's software CPU
translator, and allows a longer cold boot. This mode is slower than hardware
acceleration; a successful build/upload must not be reported as a successful
emulator test unless the instrumentation step itself passes.

The workflow also verifies that the packaged Android copies of
`index.html`, `app.js`, and `style.css` are byte-identical to the PWA\nfiles under `web/`. This prevents a browser-only feature from silently\nbeing omitted from the APK.\n\nThe workflow artifact is named pychess-android-debug-<commit SHA> and
contains app-debug.apk, its SHA-256 checksum, and test reports. The APK is an
experimental debug build, not a signed stable release.

## Install on a phone

1. Download app-debug.apk from the successful Android workflow artifact.
2. Open the APK on the Android phone and approve installation from that source
   when Android asks. No computer is required.
3. Open PyChess. The engine and interface run locally on the phone; no account
   or network connection is needed after installation.
4. Test the teaching mode, selecting white pieces and reviewing legal arrows,
   then test normal play against the engine at several search depths.

The app currently targets API 35 and requires Android API 24 or newer. The
package includes arm64-v8a, armeabi-v7a, x86, and x86_64 ABIs.

## Important limits

- The emulator smoke test is not a substitute for testing on the user's
  physical Android device, especially for performance, battery use, memory
  pressure, lifecycle interruptions, and device-specific WebView behavior.
- This first package is a debug APK with no release signing or Play Store
  publication claim.
- The embedded-UCI adapter must remain covered by Python regression tests and
  the Android emulator smoke test. Desktop execution continues using the
  existing subprocess-based UCI bridge.
