# PyChess — Independent Engineering Review Brief

**Prepared:** 2026-12-14  
**Repository:** [abac332211-droid/PyChess](https://github.com/abac332211-droid/PyChess)  
**Purpose:** Request a rigorous, evidence-based independent review of the stacked PR series and the next engine-strength work.  
**Status:** Review brief only. This document does not approve, merge, or declare a release.

## 1. Review boundaries and non-negotiable constraints

The reviewer must perform a fresh, live inspection of GitHub and the exact commit trees before reaching conclusions. Treat every SHA and CI result below as an audit snapshot, not as proof that the repository has not changed since this document was prepared.

- Do not merge any pull request.
- Do not push commits, edit files, change branch references, retarget PR bases, change Draft/Ready status, request reviewers, or post reviews/comments.
- Do not force-push, squash, rebase, or rewrite history.
- Do not treat a green CI run as human approval, release approval, or proof of real-device behavior.
- Do not infer that a test passed unless its run is attached to the exact head SHA being reviewed and its conclusion is visible.
- Do not report a defect solely from a stale PR diff, preview, or obsolete workflow run.
- If live state differs from this snapshot, stop and report the exact discrepancy before drawing conclusions.
- Read-only review only. Return proposed patches or recommendations separately; do not apply them.

## 2. PR stack snapshot

The intended dependency chain is:

`main → #20 → #21 → #22 → #23`

| PR | Purpose | Snapshot head | Intended base |
|---|---|---|---|
| [#20](https://github.com/abac332211-droid/PyChess/pull/20) | Strict FEN validation and bounded UCI search shutdown | `9ef08bfbc20e91be4f018c31969b91f7bcb87657` | `main` |
| [#21](https://github.com/abac332211-droid/PyChess/pull/21) | Independent opponent levels and history-backed undo | `2946cc4f9a1317916442b6765d1a4598bd0dfb64` | #20 |
| [#22](https://github.com/abac332211-droid/PyChess/pull/22) | Stale draw-claim response handling and UCI process reaping | `3d29b16392e30b42e97c59b7b875748147ecf58a` | #21 |
| [#23](https://github.com/abac332211-droid/PyChess/pull/23) | Bounded local HTTP admission and surfaced game-save failures | `42e99cab2a90f3207ee4165577f9624491db5a9a` | #22 |

Snapshot base for #20 / `main`: `d7440f6172ee2d530b4212e886a59ae02819c9b6`.

A previous integration commit updated #21 while preserving the prior #21 feature history:
- `2946cc4f9a1317916442b6765d1a4598bd0dfb64`
- Expected parents: prior #21 head `658ec1cde40c7f327447faddfd56a605bdcdde1c` and #20 head `9ef08bfbc20e91be4f018c31969b91f7bcb87657`.

A subsequent integration commit updated #22:
- `3d29b16392e30b42e97c59b7b875748147ecf58a`
- Expected parents: prior #22 head `a864d3545fd0e5f81e1b7e5997075f9f09b5d374` and updated #21 head `2946cc4f9a1317916442b6765d1a4598bd0dfb64`.

A subsequent integration commit updated #23:
- `42e99cab2a90f3207ee4165577f9624491db5a9a`
- Expected parents: prior #23 head `969b02e07e8e2af79baafe71679cef8241a17863` and updated #22 head `3d29b16392e30b42e97c59b7b875748147ecf58a`.

**Required:** independently verify all parent relationships, branch refs, PR base/head refs, merge-base relationships, and the actual contents of the resulting trees. Do not assume the expected parents are correct without checking Git objects.

## 3. Previously identified high-risk issue: UCI stdout shutdown

An earlier review identified this unsafe pattern in the old #22/#23 versions:

```python
reader.join(timeout=1.0)
if reader.is_alive():
    try:
        if proc.stdout is not None:
            proc.stdout.close()
    except (OSError, ValueError):
        pass
    reader.join(timeout=1.0)
```

The concern is cross-thread closure of a `TextIOWrapper` while its reader thread may be blocked inside a read operation. Closing it from another thread can contend on internal I/O locks and potentially block the shutdown path itself.

The newer #20-based shutdown design was intended to:
- avoid cross-thread `TextIOWrapper.stdout.close()` while the reader remains active;
- retain process/session references if termination or reader shutdown cannot be confirmed;
- surface a bounded termination failure rather than pretending the session is gone;
- prevent a replacement engine process from starting over an unconfirmed live session.

The #22/#23 integration updates were intended to preserve this lifecycle contract while retaining their own changes.

### Required deep review

Inspect the complete lifecycle, not just the presence or absence of the string `stdout.close()`:
- process creation, reader-thread ownership, EOF, exceptions, and thread termination;
- shutdown ordering and all timeout/deadline calculations;
- terminate/kill/wait behavior, including process descendants where applicable;
- session reference retention and clearing;
- races between stop, replacement, new search, stale callbacks, and application shutdown;
- lock ownership and lock ordering;
- whether every failure path is bounded and observable;
- whether cleanup can be retried safely;
- whether a failed shutdown can leak a process, thread, pipe, or descriptor;
- whether tests can hang indefinitely under a genuine blocked read.

Examine and extend (as recommendations only) lifecycle tests for:
1. a reader blocked in stdout read;
2. a child that ignores terminate;
3. a child that cannot be reaped after kill;
4. a reader that exits just before/after the shutdown deadline;
5. concurrent stop calls;
6. attempted replacement while the old session is unconfirmed;
7. late stdout/stderr data and stale bestmove delivery;
8. exceptions during pipe reads and process waits.

Do not accept a test that merely mocks `is_alive()` if it fails to exercise the actual synchronization and I/O behavior.

## 4. PR-specific review scope

### #20 — baseline lifecycle and FEN contract
Review:
- strict versus compatibility FEN parsing and state preservation after invalid input;
- bounded UCI search cancellation and superseded-worker behavior;
- process/session shutdown and replacement invariants;
- correctness of tests for non-cooperative workers and child processes;
- API compatibility and error semantics.

Do not reopen or redesign this PR merely because a later PR needs integration. Identify a concrete regression or correctness defect first.

### #21 — opponent levels, undo, and UI
Review:
- level configuration isolation and whether settings leak between games/sessions;
- MultiPV completeness and legal-move validation before selecting an opponent move;
- cancellation, stale search results, and state synchronization;
- undo/history consistency across captures, promotions, castling, en passant, and game termination;
- mobile layout, accessibility, and web/Android asset parity;
- whether the feature branch truly includes the exact #20 changes in its tested tree.

### #22 — stale draw claims and UCI process reaping
Review:
- stale draw-claim response handling under reordered/late HTTP and UI events;
- UCI shutdown safety against #20's lifecycle contract;
- process reaping, retained references, and prevention of overlapping engine sessions;
- Android WebView callback waits and total-deadline handling;
- test reliability and whether emulator tests cover the relevant race paths.

### #23 — bounded HTTP admission and save failures
Review:
- admission limit correctness under bursts, disconnects, exceptions, and slow clients;
- request-body timeout behavior for partial, absent, oversized, and malformed bodies;
- semaphore/permit release on every path;
- denial-of-service and resource-exhaustion risks;
- local HTTP server lifecycle and Android host integration;
- persistence failure reporting, recovery, and user-visible data-loss semantics;
- embedded web asset parity;
- 16 KB native-library alignment audit: verify what it actually inspects and what it does not prove.

## 5. CI evidence: what must be revalidated

The following run IDs were cited in the previous audit snapshot:

| PR | Workflow | Run ID |
|---|---|---:|
| #22 | Python + Browser integration | [49228647640](https://github.com/abac332211-droid/PyChess/actions/runs/49228647640) |
| #22 | Android build / instrumentation | [49228647622](https://github.com/abac332211-droid/PyChess/actions/runs/49228647622) |
| #23 | Python + Browser integration | [49229122298](https://github.com/abac332211-droid/PyChess/actions/runs/49229122298) |
| #23 | Android build / instrumentation | [49229122365](https://github.com/abac332211-droid/PyChess/actions/runs/49229122365) |

The prior report stated that Python 3.11/3.12, engine selftests, evaluation/Zobrist, perft, Browser/Playwright, APK build, Android instrumentation, and the 16 KB alignment audit passed on the updated #22/#23 heads. This is a claim to verify, not an assumption.

For each workflow:
- confirm the workflow's tested SHA equals the current PR head SHA;
- inspect every job and step, not only the aggregate conclusion;
- distinguish skipped, neutral, cancelled, and successful jobs;
- inspect test counts, skips, warnings, retries, and artifacts;
- verify Android instrumentation actually executed and did not merely build an APK;
- inspect browser console errors and failed network requests;
- establish whether the 16 KB check inspected all packaged native libraries and ELF load-segment alignment;
- report emulator/API/ABI/device configuration and its limitations.

CI success does not establish physical-device compatibility, release signing, Play Store readiness, security completeness, or statistical playing-strength improvement.

## 6. Independent review of engine-strength proposals

Do not modify engine evaluation/search until a reproducible baseline exists.

### A. A/B playing-strength harness — highest priority
Assess the design and propose a reproducible engine-vs-engine harness:
- pin exact baseline and candidate SHAs;
- pin engine options, hash size, tablebase configuration, opening suite, and adjudication rules;
- use paired openings and swap colors;
- separate fixed-node and fixed-time experiments;
- retain PGNs, per-game metadata, scores, crashes, timeouts, NPS, nodes, and resource usage;
- use a statistically valid sequential test such as SPRT with documented hypotheses, alpha/beta, and Elo bounds;
- control concurrency, hardware, compiler/runtime, and random seeds where applicable;
- report confidence intervals and practical effect size, not only a win percentage.

Review whether the existing `benchmark_opponent_strength.py` measures difficulty-level calibration only, rather than engine-version strength. Do not confuse a small CI smoke test with statistically meaningful Elo evidence.

### B. SEE move ordering
The codebase was reported to contain `pychess_engine/see.py` and `tests/test_see.py`, while `use_see_ordering` was reported disabled by default. Verify the current code and call sites.

Design a controlled MVV-LVA versus SEE move-ordering experiment. Measure:
- tactical correctness and edge-case coverage;
- nodes to fixed depth / fixed node budget;
- NPS and wall-clock time;
- search stability and playing strength through paired games.

Do not recommend enabling SEE by default based solely on unit tests or a microbenchmark. Do not introduce SEE-based pruning in the same experiment.

### C. HCE evaluation
Inspect the actual evaluator before claiming it is material-plus-piece-square only. Identify existing terms and their weights. Propose isolated experiments for:
1. pawn structure;
2. passed pawns;
3. king safety;
4. mobility and bishop pair / rook-file activity.

For each feature, define exact semantics, phase interpolation, symmetry/color handling, test positions, tuning methodology, and A/B acceptance criteria. Avoid adding multiple correlated terms simultaneously.

### D. Performance and incremental evaluation
Profile first. Identify measured hot paths before proposing incremental evaluation, pawn hash tables, move-generation changes, or attack-cache changes.

If incremental evaluation is proposed, require differential tests against full recomputation after make/unmake for:
- captures, promotions, en passant, castling;
- checks and pins;
- null moves if supported;
- repetition/undo paths and randomized legal sequences.

### E. Syzygy
Distinguish sample-file support from complete tablebase coverage. Verify WDL/DTZ semantics, halfmove-clock handling, rule-50 behavior, probing conditions, missing/corrupt files, and Android storage constraints. Do not claim six- or seven-piece support without actual compatible files and reproducible tests.

### F. NNUE and multithreading
Treat both as later research tracks. Evaluate model size, training-data provenance, reproducibility, inference speed and memory on Android, incremental feature updates, thread safety, transposition-table contention, cancellation, and determinism. Do not recommend implementation before baseline measurement and a clear acceptance threshold.

## 7. Documentation accuracy
Check `DEVELOPMENT_ROADMAP_2026-12.md` and all relevant docs against the current source. In particular, an earlier review reported that the roadmap described SEE as absent even though a SEE implementation and tests existed but were not enabled by default. Confirm whether this discrepancy still exists and propose precise documentation corrections.

## 8. Required deliverable from the expert reviewer

Return a written review with the following structure:

1. **Audit identity:** date/time, repository, exact commit SHAs, PR base/head SHAs, and tools/methods used.
2. **Executive verdict:** one of `BLOCK`, `CHANGES_REQUIRED`, `CONDITIONALLY_READY`, or `READY_FOR_HUMAN_REVIEW`. Never use “approved to merge.”
3. **PR-by-PR findings:** each finding must include severity (Critical/High/Medium/Low/Info), exact file and line range, affected SHA, reproducible scenario, impact, and a concrete remediation.
4. **Cross-PR integration:** confirm commit ancestry and explain whether each PR's diff is evaluated against the correct base. Identify duplicated, overwritten, or silently lost changes.
5. **Concurrency/lifecycle analysis:** explicitly analyze the UCI process and stdout reader race, HTTP admission, stale responses, deadlines, and cleanup invariants.
6. **CI evidence matrix:** workflow URL, run ID, tested SHA, job conclusions, test counts, skipped tests, Android emulator details, browser results, and artifact links.
7. **Missing tests:** list exact race/failure cases not covered and propose deterministic tests.
8. **Engine-strength plan:** ranked experiments, baseline design, statistical methodology, and objective go/no-go criteria.
9. **Documentation corrections:** exact claims that are stale or unsupported.
10. **Limitations and residual risks:** clearly separate verified facts, inferences, and untested assumptions.
11. **Recommended next steps:** smallest safe sequence, without executing any repository mutation.

### Evidence standard
Every non-trivial finding must be backed by a permalink to the exact commit/file/line or workflow step. Quote only the minimum necessary code. If a claim cannot be verified, label it **UNVERIFIED** and state what evidence is missing. Do not invent test outcomes, device coverage, code paths, or repository state.

## 9. Current operational policy

The PR series remains subject to independent review and human approval. No PR is authorized to merge by this document. No code change, branch update, PR status transition, or review submission is authorized by this document.

The goal is a technically defensible review, not a fast green checkmark.
