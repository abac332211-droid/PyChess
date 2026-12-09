# Android release gate

## Current status: BLOCKED

This repository contains the Python chess engine and the educational-arrows web service. It does not contain an Android Gradle wrapper or Android application module, so this repository cannot produce or verify an Android APK/AAB.

A passing Python CI run is **not** Android release evidence.

## Required before Android release acceptance

1. Add or link the actual Android application source and its Gradle wrapper/build configuration.
2. Pin the Android Gradle Plugin, Gradle wrapper, SDK levels, Java toolchain, and dependency versions.
3. Build the intended release variant and retain the APK/AAB plus build metadata.
4. Run Android instrumentation/UI tests on an emulator (and device coverage where required).
5. Verify application startup, engine lifecycle, UCI communication, offline behavior, legal moves, draw/mate handling, persistence, and interruption/restart behavior in the Android host.
6. Record application ID, version code/name, min/target SDK, ABI support, signing provenance, and artifact SHA-256.
7. Keep this gate BLOCKED until the dedicated Android build and test evidence is green and reviewed.

The Python workflow reports this gate explicitly and must never be interpreted as an Android build.
