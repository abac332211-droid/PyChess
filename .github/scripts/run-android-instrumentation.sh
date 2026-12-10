#!/usr/bin/env bash
# Run from the android/ directory. This file is invoked as one command by
# android-emulator-runner because that action splits its script input by lines.
set -euo pipefail

report_dir="app/build/reports/manualInstrumentation"
mkdir -p "$report_dir"
exec > >(tee -a "$report_dir/runner.log") 2>&1

echo "=== Waiting for Android device and Package Manager ==="
package_ready=0
for attempt in $(seq 1 60); do
  device_state="$(adb get-state 2>/dev/null || true)"
  if [ "$device_state" = "device" ]; then
    booted="$(adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r' || true)"
    package_service="$(adb shell service check package 2>/dev/null || true)"
    if [ "$booted" = "1" ] && printf '%s' "$package_service" | grep -q "found"; then
      if adb shell cmd package list packages >/dev/null 2>&1; then
        package_ready=1
        break
      fi
    fi
  fi
  echo "Android is not ready (attempt ${attempt}/60; adb state: ${device_state:-unavailable})"
  sleep 5
done

if [ "$package_ready" -ne 1 ]; then
  echo "Android Package Manager did not become ready; refusing to report zero tests as acceptance."
  adb devices -l || true
  adb shell service list || true
  adb shell getprop sys.boot_completed || true
  exit 1
fi

echo "=== Emulator identity ==="
adb devices -l
adb shell getprop ro.build.version.sdk
adb shell getprop ro.build.version.codename

echo "=== Android WebView provider ==="
adb shell dumpsys webviewupdate || true
adb shell dumpsys package com.google.android.webview | grep -m 1 -E 'versionName|versionCode' || true

echo "=== Installing application and instrumentation APKs ==="
adb install -r app/build/outputs/apk/debug/app-debug.apk
adb install -r app/build/outputs/apk/androidTest/debug/app-debug-androidTest.apk

echo "=== Running AndroidJUnitRunner instrumentation ==="
set +e
adb shell am instrument -w -r org.pychess.educational.debug.test/androidx.test.runner.AndroidJUnitRunner 2>&1 | tee "$report_dir/instrumentation.log"
instrumentation_status=${PIPESTATUS[0]}
set -e

if [ "$instrumentation_status" -ne 0 ]; then
  echo "Instrumentation process exited with status $instrumentation_status"
  exit "$instrumentation_status"
fi
if grep -Eq 'FAILURES!!!|INSTRUMENTATION_FAILED|shortMsg=' "$report_dir/instrumentation.log"; then
  echo "Android instrumentation reported a test or process failure."
  exit 1
fi
if ! grep -Eq 'OK \\([1-9][0-9]* tests?\\)' "$report_dir/instrumentation.log"; then
  echo "No successful non-zero Android test count was found; refusing to report zero tests as acceptance."
  exit 1
fi

echo "Android instrumentation passed with a non-zero test count."
