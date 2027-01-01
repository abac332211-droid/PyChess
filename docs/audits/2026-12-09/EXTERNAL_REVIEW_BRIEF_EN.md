# PyChess — Independent External Review Brief

**Snapshot date:** 2026-12-09  
**Decision:** Conditional acceptance of the Python engine core as an experimental development base only. Production and Android release approval are withheld.

## Frozen references

- Repository: https://github.com/abac332211-droid/PyChess
- Current main: ba76826c53344c94bb18b6bb6774617c80f2d675
- Primary consolidation candidate PR #9: e151d8704e73ee42a996f15c32f7a28c0506e92a
- Separate UCI hardening PR #6: 2bd81ac5ce7800d7dd252b4a73d11c321dd4c579
- Engine-strength development branch snapshot: 19c935fbc3563b004827a4049ee46fe6a784536c
- Missing-regex fix commit: 2ba22c073d16caf21188d91f7f1fdaacb874cbfa

PR #9 is open, Draft, and unmerged. It combines important history/draw, TT, Syzygy, UCI error-handling, SEE, and Android work. Its Python/browser workflow passed, but its Android instrumentation test failed. It has no recorded human review at this snapshot.

## Main findings

### F-01 — High: UCI numeric upper bounds are missing from PR #9

At PR #9, pychess_engine/uci.py:38 onward, parse_go validates numeric syntax and sign but does not cap depth, mate, nodes, movetime, wtime/btime, increments, or movestogo. Move Overhead is also not capped at the setoption boundary. This is a real integration omission: PR #6 has explicit limits and regression tests, but those changes are not present in the reviewed PR #9 file.

PR #6 caps depth/mate/movestogo at MAX_PLY, UCI time values at 86,400,000 ms, nodes at 2^63−1, and Move Overhead at 5,000 ms. Port these changes and tests into the unified candidate. Do not blindly merge the entire stale PR #6 branch.

Risk: malformed or buggy UCI clients can request extremely large depths or time budgets and keep the search busy for unreasonable periods.

### F-02 — Release blocker: Android instrumentation failed

GitHub Actions run 48272668647 built the APK and test APK and uploaded artifacts/checksums, but the only instrumentation test, launchesArabicBoardAndRunsEmbeddedEngine, failed. The XML reports “Instrumentation run failed due to Process crashed.” The downloaded report does not establish a definitive application-level cause. Do not speculate about the cause; reproduce and collect a useful crash trace.

APK assembly is not proof of WebView startup, loopback API health, embedded UCI operation, installation, or physical-device compatibility.

### F-03 — Medium/high: GHI protection is a mitigation, not a proof

PR #9 adds an incremental order-sensitive 64-bit reversible-history signature to the TT key, includes the rule-50 clock and root-relative search boundary, and restores/reset state through make/unmake and null move. This is a substantive improvement. It remains theoretically collision-prone, and the tests do not prove all graph-history interactions across pruning, extensions, PVS, null move, and all search paths.

Keep the limitation explicit and add adversarial history tests. Do not claim “GHI solved.”

### F-04 — Medium: dead-position detection is intentionally incomplete

The material detector covers common insufficient-material cases but is not an exhaustive solver for every FIDE dead position. The repository documents this accurately. Preserve this limitation or implement and independently test broader coverage before claiming complete FIDE support.

### F-05 — Medium: Syzygy coverage is limited

The real fixtures are only KPvK and KQvK RTBW/RTBZ pairs; the default engine configuration is max_pieces=5, and Android does not bundle a full tablebase corpus. Root probing uses DTZ for quiet successors and leaf WDL is restricted to the documented halfmove-clock precondition, which are positive correctness choices. Do not describe the implementation as complete six/seven-piece tablebase coverage.

### F-06 — Medium: no playing-strength certification

The engine-strength pilot uses a pinned Fastchess binary, pinned main baseline, 20 opening positions, two colors per opening (40 games), 10,000 nodes per move, one thread, and deterministic settings. This is a useful regression pilot, not an Elo or SPRT result. The baseline is an earlier PyChess revision, not an external reference engine. The pilot workflow was not complete at evidence capture.

### F-07 — Medium: two Android integration paths are in flight

PR #5 and PR #9 contain distinct Android app/integration paths. Select one implementation and port the required tests/features. Do not combine both Android trees without a deliberate design decision.

### F-08 — Security boundary: EvalFile executes Python code

pychess_engine/eval.py uses importlib and exec_module to load EvalFile. Numeric validation happens after module execution. This is acceptable only for a trusted local tuning file. Never treat EvalFile as passive data or accept an untrusted file/path from a remote client. Consider a non-executable data format if untrusted tuning is required.

## Positive engineering evidence

- Strict FEN parsing and legal move generation with reversible make/unmake.
- Incremental Zobrist hashing with en-passant hashing conditioned on a legal capture.
- Differential/randomized testing against python-chess; perft, search-reference, and state-restoration tests.
- Full UCI move-history replay in the game controller with FEN/history consistency checks.
- Loopback-only HTTP server, Host/Origin validation, 32 KiB JSON cap, 512-ply history cap, and static-file allowlist.
- Search-worker failures do not fabricate scores/PVs; UCI receives bestmove 0000.
- SEE remains disabled by default after small paired benchmarks showed a time/NPS regression.
- UCI honestly advertises Threads max=1; it is not a parallel-search engine.

## CI evidence

- PR #9 Python/browser run 48272668704: Python 3.11 and 3.12, selftest/verify/perft, browser integration passed.
- PR #9 Android run 48272668647: APK assembly succeeded; instrumentation failed with process crash.
- Older engine-dev SHA 8447a79… failed test discovery due to missing import re. Commit 2ba22c… fixes it; educational workflow 48281269303 passed on that fixed SHA.
- Engine-strength pilot remained pending/in progress at evidence capture.

## Required acceptance gates

1. Port PR #6 UCI bounds and tests into PR #9.
2. Freeze one reviewed candidate SHA and rerun all Python/browser jobs on that exact SHA.
3. Resolve Android instrumentation failure; prove WebView, loopback health, and embedded-engine analysis.
4. Exercise one Android implementation on a physical device and record release-signing provenance separately.
5. Keep GHI, dead-position and Syzygy limits explicit unless stronger evidence closes them.
6. Run a statistically designed paired match with a predeclared SPRT/confidence criterion before making strength claims.

**Final disposition: ACCEPT WITH CONDITIONS — PYTHON ENGINE CORE ONLY. Not production-approved; Android release blocked.**

This packet records a source/CI review, not a substitute for an independent human review or a locally reproduced test run.