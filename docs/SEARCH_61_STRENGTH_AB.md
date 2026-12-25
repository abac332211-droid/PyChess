# SEARCH-61 equal-resource strength experiment

**Purpose:** measure whether the selective Quiescence move-generation change in PR #61 improves playing strength, not merely microbenchmark speed.

## Exact comparison

- Baseline: `4d6c19a78d00b71edcbed1f3898df10c04a67631` (the exact base SHA of PR #61).
- Candidate: `95bb9f9b410936c8c9e6b946f543bb3a00e92faf` (the exact merge commit of PR #61).
- Git comparison: candidate is exactly one commit ahead of baseline.
- The only production-engine file changed between the pair is `pychess_engine/search.py`; the other changed files are the Quiescence regression tests, its paired microbenchmark, and the search-depth workflow.
- Later changes on current `main` are deliberately excluded from both revisions.

## Equal-resource protocol

The dedicated workflow `.github/workflows/search-61-strength-ab.yml` checks out the pinned candidate and compares the pinned baseline/candidate pair using the repository's existing Fastchess harness.

Both experiments run:

- **Fixed Nodes:** identical per-move node budget (default 100,000).
- **Fixed Time:** identical UCI time control (default `10+1`).
- One thread and 32 MB hash for both engines, as configured by the harness.
- The same deterministic 320-position opening corpus and seed; color-swapped games; candidate is SPRT H1.
- SPRT hypotheses: Elo0=0, Elo1=2 by default, alpha=0.05, beta=0.05.
- At least 20 paired opening rounds are required for strength inference; 100 are recommended for the initial run.

The runner validates Fastchess NDJSON events and PGN against legal move replay, verifies color-swapped opening pairs, and retains raw logs and match evidence. A valid completed experiment can still be statistically inconclusive.

## Interpretation

- Improvement in Fixed Nodes and Fixed Time with valid H1 SPRT acceptance in both modes is evidence in favour of the candidate.
- Fixed Nodes is the stronger discriminator for search decision quality at an equal node budget.
- Fixed Time tests the practical combined effect of search speed and decision quality under equal wall-clock budgets.
- Faster NPS or a successful Quiescence microbenchmark is not an Elo gain.
- If either experiment is missing, invalid, or inconclusive, the overall conclusion remains inconclusive.

## Execution

After this PR is merged, open Actions → **PyChess SEARCH-61 equal-resource playing-strength A/B** → Run workflow. Keep the default 100 paired rounds for the first proper measurement. The workflow is manual by design; creating this PR does not start matches.
