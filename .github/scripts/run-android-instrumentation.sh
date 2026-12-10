#!/usr/bin/env bash
# Run from the android/ directory. This file is invoked as one command by
# android-emulator-runner because that action splits its script input by lines.
set -euo pipefail

report_dir="app/build/reports/manualInstrumentation"
mkdir -p "$report_dir"
exec > >(tee -a "$report_dir/runner.log") 2>&1

capture_failure_diagnostics() {
  local original_status="${1:-1}"
  trap - EXIT

  if [ "$original_status" -eq 0 ]; then
    exit 0
  fi

  echo "=== Collecting Android failure diagnostics (exit status: $original_status) ==="
  set +e

  {
    echo "=== Failure diagnostic timestamp (UTC) ==="
    date -u +"%Y-%m-%dT%H:%M:%SZ"

    echo
    echo "=== ADB device state ==="
    adb devices -l

    echo
    echo "=== Device identity and boot state ==="
    adb shell getprop ro.build.fingerprint
    adb shell getprop ro.build.version.sdk
    adb shell getprop sys.boot_completed

    echo
    echo "=== Relevant processes ==="
    adb shell ps -A | grep -E 'org\.pychess|androidx\.test|webview|chromium|chaquopy' || true

    echo
    echo "=== Activity process state ==="
    adb shell dumpsys activity processes

    echo
    echo "=== Application process exit history ==="
    adb shell dumpsys activity exit-info org.pychess.educational.debug
    adb shell dumpsys activity exit-info org.pychess.educational.debug.test

    echo
    echo "=== Latest ActivityManager ANR ==="
    adb shell dumpsys activity lastanr

    echo
    echo "=== Recent application ANR DropBox entries ==="
    adb shell dumpsys dropbox --print data_app_anr

    echo
    echo "=== Application memory state ==="
    adb shell dumpsys meminfo org.pychess.educational.debug

    echo
    echo "=== Application package state ==="
    adb shell dumpsys package org.pychess.educational.debug
    adb shell dumpsys package org.pychess.educational.debug.test

    echo
    echo "=== WebView provider state ==="
    adb shell dumpsys webviewupdate
  } > "$report_dir/failure-device-state.log" 2>&1

  adb logcat -b all -d -v threadtime -t 12000 \
    > "$report_dir/failure-logcat.log" 2>&1
  local logcat_status=$?

  if [ "$logcat_status" -ne 0 ]; then
    echo "adb logcat collection failed with status $logcat_status" \
      >> "$report_dir/failure-device-state.log"
  fi

  echo "Android failure diagnostics written under $report_dir/"
  exit "$original_status"
}

trap 'capture_failure_diagnostics "$?"' EXIT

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

# Keep the failure log focused on this instrumentation attempt, not emulator boot.
adb logcat -b all -c || true
echo "=== Running AndroidJUnitRunner instrumentation ==="
set +e
adb shell am instrument -w -r \
  -e class org.pychess.educational.MainActivitySmokeTest \
  org.pychess.educational.debug.test/androidx.test.runner.AndroidJUnitRunner 2>&1 \
  | tee "$report_dir/instrumentation.log"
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
if ! grep -Eq 'OK \([1-9][0-9]* tests?\)' "$report_dir/instrumentation.log"; then
  echo "No successful non-zero Android test count was found; refusing to report zero tests as acceptance."
  exit 1
fi

echo "Android instrumentation passed with a non-zero test count."
