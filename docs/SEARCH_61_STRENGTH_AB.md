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
- The same deterministic 640-position opening corpus and seed; color-swapped games; candidate is SPRT H1.
- SPRT hypotheses: Elo0=0, Elo1=+2, alpha=0.05, beta=0.05, with Fastchess logistic pentanomial statistics explicitly enabled via `-report penta=true`.
- A color-swapped pair is one pentanomial observation across the five bins LL, LD, (WL+DD), WD, WW; the completed-round count is checked against the actual SPRT reachability floor.
- For these hypotheses, Fastchess v1.8.3-alpha's pentanomial logistic LLR reaches H0 first at **511 paired rounds** in the all-candidate-losses best case (510 remains above the lower boundary); it reaches H1 first at **513 paired rounds** in the all-candidate-wins best case (512 remains below the upper boundary). The workflow defaults to 640 and rejects caps below the larger floor, 513.
- Every scheduled pair consumes a distinct opening from the 640-position suite; the book does not wrap around before the allowed cap.
- An H1 finish reported below 513 completed pairs or an H0 finish below 511 completed pairs is rejected as inconsistent with the pinned Fastchess statistic. H0 can therefore be accepted two pairs earlier than H1, but neither boundary is accepted below its own reachability floor.
- The 511/513 thresholds are mathematical reachability floors under the extreme all-losses/all-wins outcomes, not power guarantees. A 640-round run can still finish inconclusive; it must never be described as proof of a strength change unless the SPRT decision is accepted.

The runner validates Fastchess NDJSON events and PGN against legal move replay, verifies color-swapped opening pairs, and retains raw logs and match evidence. The report also records candidate W/D/L and draw rate, W/D/L split by candidate color, pentanomial-bin counts, stopping pair/time, opening-family strata, and randomized-order quartiles. A valid completed experiment can still be statistically inconclusive. Each seed/mode reports a per-run `no_decision_at_cap` indicator; one seed is one replicate and cannot estimate a population no-decision rate. That rate requires independent opening-seed replications.

## Interpretation

- Improvement in Fixed Nodes and Fixed Time with valid H1 SPRT acceptance in both modes is evidence in favour of the candidate.
- Fixed Nodes is the stronger discriminator for search decision quality at an equal node budget.
- Fixed Time tests the practical combined effect of search speed and decision quality under equal wall-clock budgets.
- Faster NPS or a successful Quiescence microbenchmark is not an Elo gain.
- If either experiment is missing, invalid, or inconclusive, the overall conclusion remains inconclusive.

## Execution

The dedicated workflow is manual for post-merge reruns. A one-off PR-scoped A/B validation run was started from harness commit `30ddfc1e5cc424b5c595e4dedcad5b9e822b67d3` after its Python and browser gates passed; it is intentionally not re-triggered on every subsequent documentation/CI commit. The older generic A/B workflow's default cap is aligned to 640, while its two-round push smoke remains explicitly non-evaluable. PR #74 also adds a guarded job to the established pull-request CI workflow; it runs only for PR number 74, after Python/browser validation, and checks out the current harness revision separately from the exact baseline and candidate engine commits. This permits the current harness to execute the pinned SEARCH-61 pair before PR #74 is merged. The harness SHA and script checksum are retained in the report. Keep the default 640 paired rounds. A completed run that does not cross the SPRT boundary remains inconclusive.
