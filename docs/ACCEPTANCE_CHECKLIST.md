# PyChess v5.4.2 — Acceptance Checklist

**Branch:** `review/pychess-v5.4.2`  
**PR:** [#1](https://github.com/abac332211-droid/PyChess/pull/1)  
**Rule:** A checkbox may be marked complete only when the evidence (commit, command output, or review record) is attached. Uploading a file is not test evidence.

## A. Source completeness

- [ ] Restore the exact `pychess_engine/__init__.py` from v5.4.1.
- [ ] Restore the exact `pychess_engine/constants.py` from v5.4.1.
- [ ] Restore the exact `pychess_engine/eval.py` from v5.4.1.
- [ ] Restore the exact `pychess_engine/book.py` from v5.4.1.
- [ ] Restore the exact `pychess_engine/perft.py` from v5.4.1.
- [ ] Restore the exact `tests/test_zobrist_and_moves.py` from v5.4.1.
- [ ] Restore the exact `tests/test_perft.py` from v5.4.1.
- [ ] Restore and review `tests/test_eval.py`; fix the invalid h1-pawn FEN / expected-score inconsistency based on intended semantics.
- [ ] Confirm all imports resolve from a clean checkout with no local-only files.

## B. Correctness and targeted regression tests

- [ ] Independently recompute Zobrist after every make and unmake.
- [ ] Cover en passant, promotions, captures, both castling directions, rights changes, and multi-ply make/unmake.
- [ ] Confirm quiescence detects stalemate before stand pat and beta cutoff.
- [ ] Confirm quiescence searches evasions while in check and returns mate if none exist.
- [ ] Confirm checkmate takes precedence over 50-/75-move draw handling.
- [ ] Confirm `go nodes N` terminates at the required node bound and reports the final count.
- [ ] Confirm Syzygy WDL ±1 is treated as cursed/blessed draw where the 50-move rule applies.
- [ ] Confirm any root-probe failure aborts partial tablebase selection and falls back to normal search.
- [ ] Test Syzygy positions around the 50-move boundary and repetition-sensitive choices.
- [ ] Test TT minimum/maximum allocation, invalid sizes, resizing, array consistency, clearing, and memory release.
- [ ] Confirm ponder events are per-search and the previous worker is fully terminated before replacement.
- [ ] Repeat rapid ponder replacement stress tests and assert no worker overlap and exactly-once bestmove behavior.

## C. Required verification evidence

- [ ] `python engine.py selftest` — attach full output and exit code.
- [ ] `python engine.py verify` — attach full output and exit code.
- [ ] `python engine.py perft` — attach full output and exit code.
- [ ] UCI protocol smoke test — attach command transcript.
- [ ] Run from a clean checkout at the exact PR head commit.
- [ ] Record Python version, OS, hardware, dependencies, and tested commit SHA.

## D. Strength and release gates

- [ ] Fix and freeze benchmark configuration, opening suite, hardware, and engine options.
- [ ] Predeclare SPRT hypotheses/bounds and stopping criteria.
- [ ] Run controlled match testing; report games, score, uncertainty, and full configuration.
- [ ] Do not claim Elo gain from self-play alone.
- [ ] Produce and test a reproducible EXE/APK/installer only after all correctness gates pass.
- [ ] Attach checksums and build instructions for any release artifact.
- [ ] Obtain expert review and approval before merge.

## Current recorded state

- [x] v5.4.2 patch snapshot and its listed test files are present on the review branch.
- [x] Missing baseline files are documented in `V5.4.2_BASELINE_GAPS.md`.
- [x] Static source review completed and recorded in `docs/STATIC_SOURCE_REVIEW_V5.4.2.md` (findings only; fixes not claimed).
- [x] Reproducible validation instructions and a hash-pinned test dependency are documented.
- [x] CI source-completeness gate added and accepted by GitHub Actions.
- [x] CI run #7 checked out commit `7ca69c70a73032d7afae072e724c9ea20935ae3f`, used Python 3.12.16, and failed the explicit source gate with exit code 1 after listing all eight missing paths.
- [x] CI run #13 checked out branch head `0ba45c8f0193a4c146d665e52b85fb32b41564ae`, used Python 3.12.16, and independently reconfirmed the same eight missing paths; the dependent test matrix was skipped. See `docs/EXECUTION_EVIDENCE_2026-12-08.md`.
- [ ] Exact baseline files restored from the original v5.4.1 source.
- [ ] Invalid FEN/evaluation assertion corrected against the original test semantics.
- [ ] Full unittest/selftest/verify/perft suite executed and passed.
- [ ] Full UCI protocol and repeated concurrency stress suite executed and passed.
- [ ] Expert review approved.
- [ ] Merge/release authorized.

**Current status: BLOCKED — NOT READY TO MERGE OR RELEASE.** CI has proved the source-completeness blocker, but the dependent test matrix was skipped. This checklist does not certify engine correctness or a passing test run.
