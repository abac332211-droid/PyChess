# Evidence index — PyChess independent review

## Frozen commit references
- main: https://github.com/abac332211-droid/PyChess/commit/ba76826c53344c94bb18b6bb6774617c80f2d675
- PR #9 candidate: https://github.com/abac332211-droid/PyChess/commit/e151d8704e73ee42a996f15c32f7a28c0506e92a
- PR #6 UCI hardening: https://github.com/abac332211-droid/PyChess/commit/2bd81ac5ce7800d7dd252b4a73d11c321dd4c579
- engine-dev snapshot: https://github.com/abac332211-droid/PyChess/commit/19c935fbc3563b004827a4049ee46fe6a784536c
- regex import fix: https://github.com/abac332211-droid/PyChess/commit/2ba22c073d16caf21188d91f7f1fdaacb874cbfa

## Pull requests
- PR #5 Android alternative path: https://github.com/abac332211-droid/PyChess/pull/5
- PR #6 UCI/EvalFile/Syzygy hardening: https://github.com/abac332211-droid/PyChess/pull/6
- PR #7 Syzygy, EvalFile, UCI and draw handling: https://github.com/abac332211-droid/PyChess/pull/7
- PR #8 game history and FIDE draw handling: https://github.com/abac332211-droid/PyChess/pull/8
- PR #9 consolidation/release gate: https://github.com/abac332211-droid/PyChess/pull/9
- PR #10 TT history and ponderhit: https://github.com/abac332211-droid/PyChess/pull/10

## CI run evidence
- PR #9 Python/browser: https://github.com/abac332211-droid/PyChess/actions/runs/48272668704
  - Python 3.11 and 3.12, engine selftest/verify/perft and browser integration succeeded.
- PR #9 Android: https://github.com/abac332211-droid/PyChess/actions/runs/48272668647
  - APK/test APK build, checksums, and artifact upload succeeded.
  - Instrumentation test failed; XML reports process crash, without a conclusive application stack trace.
- engine-dev previous failed CI: https://github.com/abac332211-droid/PyChess/actions/runs/48281085016
  - Test discovery failed importing tools/run_engine_match_baseline.py because re was not imported at that historical SHA.
- post-fix educational CI: https://github.com/abac332211-droid/PyChess/actions/runs/48281269303
  - Succeeded after commit 2ba22c... added the regex import.
- strength pilot run (cancelled earlier attempt): https://github.com/abac332211-droid/PyChess/actions/runs/48281085234
- new strength pilot at capture time: pending/in progress on later commits; no final strength result included.

## Downloaded test report evidence
PR #9 Android workflow artifact:
- Artifact ID: 16268723220
- Name: pychess-android-test-reports-d25efccd422622ca6656af89180afa0283305e13
- Artifact digest: sha256:6c76143e8387741b97e93dc34567795fcab3a949f8212a13eb931100b3a3a71e
- Test XML: one instrumentation test, one failure; failure text: “Instrumentation run failed due to Process crashed.”
- The report does not prove the precise crash cause.

PR #9 APK artifact:
- Artifact ID: 16268785060
- Name: pychess-android-debug-d25efccd422622ca6656af89180afa0283305e13
- Digest: sha256:ff5ef4c0c0872ee91bba883c2b15d9e1012f1892dc8ec47b397133757ae84922

## Source entry points
- UCI limits in PR #9: https://github.com/abac332211-droid/PyChess/blob/e151d8704e73ee42a996f15c32f7a28c0506e92a/pychess_engine/uci.py#L38
- UCI limits in PR #6: https://github.com/abac332211-droid/PyChess/blob/2bd81ac5ce7800d7dd252b4a73d11c321dd4c579/pychess_engine/uci.py
- Search and TT key: https://github.com/abac332211-droid/PyChess/blob/e151d8704e73ee42a996f15c32f7a28c0506e92a/pychess_engine/search.py
- Position and reversible-history fingerprint: https://github.com/abac332211-droid/PyChess/blob/e151d8704e73ee42a996f15c32f7a28c0506e92a/pychess_engine/position.py
- Syzygy root/leaf path: https://github.com/abac332211-droid/PyChess/blob/e151d8704e73ee42a996f15c32f7a28c0506e92a/pychess_engine/syzygy.py
- EvalFile execution boundary: https://github.com/abac332211-droid/PyChess/blob/e151d8704e73ee42a996f15c32f7a28c0506e92a/pychess_engine/eval.py
- HTTP local-origin guard and API caps: https://github.com/abac332211-droid/PyChess/blob/e151d8704e73ee42a996f15c32f7a28c0506e92a/educational_arrows/server.py
- Android release gates: https://github.com/abac332211-droid/PyChess/blob/e151d8704e73ee42a996f15c32f7a28c0506e92a/docs/ANDROID_RELEASE_GATE.md
- Known limitations: https://github.com/abac332211-droid/PyChess/blob/e151d8704e73ee42a996f15c32f7a28c0506e92a/docs/RELEASE_ACCEPTANCE.md

## Reproducing the exact source
Full source archive for the pinned PR #9 SHA:
https://github.com/abac332211-droid/PyChess/archive/e151d8704e73ee42a996f15c32f7a28c0506e92a.zip

Or:
1. git clone https://github.com/abac332211-droid/PyChess.git
2. cd PyChess
3. git fetch origin
4. git checkout e151d8704e73ee42a996f15c32f7a28c0506e92a

Do not review the moving branch name without confirming that it still points to the pinned SHA.

## Review limitations
This review used GitHub source/diff and recorded CI/test artifacts. A local git clone and local test execution were unavailable in the review runtime. No physical Android device was tested. No Elo/SPRT result was available.