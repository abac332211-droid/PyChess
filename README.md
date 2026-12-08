# PyChess — v5.4.2 review branch

This branch exposes the v5.4.2 source patch and regression tests for expert review.

- Branch: `review/pychess-v5.4.2`
- Pull request: [#1 — Draft review](https://github.com/abac332211-droid/PyChess/pull/1)
- [Engineering audit and review gates](docs/ENGINEERING_AUDIT_V5.4.2.md)
- [Static source findings](docs/STATIC_SOURCE_REVIEW_V5.4.2.md)
- [Actual CI execution evidence](docs/EXECUTION_EVIDENCE_2026-12-08.md)
- [Acceptance checklist](docs/ACCEPTANCE_CHECKLIST.md)
- [Reproducible validation environment](docs/REPRODUCIBLE_VALIDATION.md)
- [CI workflow](.github/workflows/ci.yml)
- [Pinned test dependency](requirements-test.txt)
- [Missing v5.4.1 baseline files](V5.4.2_BASELINE_GAPS.md)

## Current status

**This is an incomplete review snapshot, not a complete runnable release.**

The repository's initial `main` branch contained only its README. The v5.4.2 patch was supplied without the unchanged v5.4.1 baseline files listed in `V5.4.2_BASELINE_GAPS.md`; those eight files are required by the submitted engine and tests. Do not add placeholder modules or treat this branch as self-contained until the exact baseline sources have been restored.

A CI workflow now blocks the test matrix until all eight exact baseline paths are present. This is intentional: the absence of required source must fail visibly rather than produce a misleading green result. The full test job is configured for Python 3.11, 3.12, and 3.13, using a hash-pinned `chess==2.0.0` dependency for Syzygy-related tests. CI run #7 checked out commit `7ca69c70a73032d7afae072e724c9ea20935ae3f`, reached the source-completeness gate, and failed with exit code 1 after listing all eight missing files. The dependent test matrix was skipped; see the execution evidence report.

Static inspection found concrete review targets in TT clock context, null-move halfmove handling, atomic TT resizing and Hash bounds, maximum-ply terminal detection, quiescence repetition handling, monotonic timekeeping, and the advertised UCI Ponder option. Details and exact source locations are documented in `docs/STATIC_SOURCE_REVIEW_V5.4.2.md`. These are not yet code fixes.

No unittest suite, selftest, verify, perft, full UCI matrix, Elo match, or packaging build is claimed as completed. The eight missing baseline files are still a merge blocker. The branch currently contains source files and tests only; no EXE, APK, installer, or other executable release artifact is included.

## Required sequence

1. Restore the exact eight baseline files from the original v5.4.1 source.
2. Resolve the invalid FEN and expected-score inconsistency in `tests/test_eval.py` without weakening strict FEN validation.
3. Review and fix the static source findings, retaining the behavior already shown to be safe.
4. Run the complete CI/test sequence from a clean checkout and attach full logs, exit codes, skipped-test reasons, and the exact tested commit.
5. Complete objective strength testing and expert review before merge or release.
