# PyChess — v5.4.2 review branch

This branch exposes the v5.4.2 source patch and regression tests for expert review.

- Branch: `review/pychess-v5.4.2`
- Pull request: [#1 — Draft review](https://github.com/abac332211-droid/PyChess/pull/1)
- [Engineering audit and review gates](docs/ENGINEERING_AUDIT_V5.4.2.md)
- [Acceptance checklist](docs/ACCEPTANCE_CHECKLIST.md)
- [Missing v5.4.1 baseline files](V5.4.2_BASELINE_GAPS.md)

## Current status

**This is an incomplete review snapshot, not a complete runnable release.**

The repository's initial `main` branch contained only its README. The v5.4.2 patch was supplied without the unchanged v5.4.1 baseline files listed in `V5.4.2_BASELINE_GAPS.md`; those eight files are required by the submitted engine and tests. Do not add placeholder modules or treat this branch as self-contained until the exact baseline sources have been restored.

No selftest, verify, perft, UCI concurrency suite, Elo match, or packaging build is claimed as completed by the upload process. The launcher currently defines `python engine.py selftest`, `python engine.py verify`, and `python engine.py perft`, but those commands depend on the missing baseline modules.

## Review sequence

1. Restore the exact eight baseline files from v5.4.1.
2. Review and correct the noted `tests/test_eval.py` FEN/expectation issue.
3. Run the verification commands and attach full output plus the tested commit SHA.
4. Complete the concurrency, Zobrist, quiescence, Syzygy, and transposition-table gates in the audit.
5. Obtain expert approval before merging or producing a release build.

The branch currently contains source files and tests only. No EXE, APK, installer, or other executable release artifact is included.
