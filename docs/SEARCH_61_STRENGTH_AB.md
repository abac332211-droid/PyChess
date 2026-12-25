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
- A strength conclusion is gated on **at least 20 completed paired opening rounds in each resource mode**; the report uses completed rounds, never the requested cap, for this check.
- For the fixed SPRT hypotheses (Elo0=0, Elo1=+2, alpha=beta=0.05), the Fastchess logistic all-wins calculation shows that **257 paired rounds** are the minimum cap at which H1 can be reached at all. The workflow therefore defaults to 320 and rejects caps below 257.
- 257 is only a mathematical reachability floor under the extreme all-wins outcome, not a power guarantee. A valid 320-round run can still finish inconclusive; it must never be described as proof of a strength change unless the SPRT decision is accepted.

The runner validates Fastchess NDJSON events and PGN against legal move replay, verifies color-swapped opening pairs, and retains raw logs and match evidence. A valid completed experiment can still be statistically inconclusive.

## Interpretation

- Improvement in Fixed Nodes and Fixed Time with valid H1 SPRT acceptance in both modes is evidence in favour of the candidate.
- Fixed Nodes is the stronger discriminator for search decision quality at an equal node budget.
- Fixed Time tests the practical combined effect of search speed and decision quality under equal wall-clock budgets.
- Faster NPS or a successful Quiescence microbenchmark is not an Elo gain.
- If either experiment is missing, invalid, or inconclusive, the overall conclusion remains inconclusive.

## Execution

After this PR is merged, open Actions → **PyChess SEARCH-61 equal-resource playing-strength A/B** → Run workflow. Keep the default 320 paired rounds. The workflow is manual by design; creating this PR does not start matches. The harness independently rejects a round cap that cannot reach the H1 boundary even in the all-wins best case, and it refuses a strength conclusion unless both modes actually complete at least 20 paired rounds. A completed run that does not cross the SPRT boundary remains inconclusive.
