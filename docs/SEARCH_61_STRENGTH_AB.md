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

The dedicated `.github/workflows/search-61-strength-ab.yml` workflow is manual-only (`workflow_dispatch`). It is **not** wired into the pull-request CI workflow. The PR checks run functional, browser, search-depth, and Quiescence validation; none of those jobs runs the SEARCH-61 Fixed Nodes or Fixed Time tournaments. The earlier one-off PR-scoped runs are historical attempts, not evidence that the current manual workflow has completed.

Those earlier attempts exposed an execution-capacity blocker: Fixed Nodes reached its 9,000-second per-mode timeout after only 6–8 completed color-swapped opening pairs. Fixed Time stopped after 5–16 pairs when Fastchess emitted `No info line available to extract score from engine PyChess-baseline`. These are invalid/incomplete measurements, not SPRT outcomes. The current dedicated workflow still caps each mode at 150 minutes, so it cannot be treated as a viable 640-pair run under the observed Fixed Nodes throughput.

Do not dispatch the full experiment until the runner can preserve the exact 640-opening corpus, deterministic order, color-swapped pair integrity, and cumulative pentanomial SPRT evidence across resumable execution segments (or equivalent adequate execution capacity is provided). Any segmented implementation must be validated before use; changing the resource budgets, pinned engine SHAs, opening seed, or statistical protocol is not an acceptable shortcut. The harness SHA and script checksum must remain recorded. A completed run that does not cross the SPRT boundary remains inconclusive.


## Resumability implementation status

The current implementation is an initial safety layer, not approval to launch the 640-pair experiment:

- tools/benchmark_engine_ab.py refuses to overwrite any existing raw evidence and streams Fastchess stdout/stderr directly to files. On its own timeout it sends SIGTERM first and escalates only after a grace period.
- tools/benchmark_engine_ab_resume.py adds strict experiment-identity checks, atomic JSON state writes, a SHA-256 chained event journal, per-batch evidence manifests, an idempotent batch registry, a color-aware pair ledger, quarantine on ambiguity, exact Fastchess logistic-pentanomial LLR calculation, and Fastchess config-stat reconstruction from complete pairs only.
- The Baseline and Candidate original pychess_engine/uci.py Git blob IDs were both verified as 7f3527d40b96c2db0ba6a9f7374437670a1e2a14; the original pychess_engine/search.py blobs differ as expected.

**Not yet proven / still HOLD:** the existing search-61-strength-ab.yml runner does not yet orchestrate multiple persisted batches, download and verify a previous-run Artifact, repair a completed first leg without replaying it, or use the external pair ledger to rebuild the Fastchess resume config. The new persistence primitives and tests are not a substitute for that integration. Fastchess -config alone loses an unfinished first leg of a two-game pair. No full strength tournament has been run.

The validation workflow added for this change runs unit tests, a cross-job Artifact checkpoint/restore check, and a short Fastchess Strict smoke test. These checks are protocol/recovery validation only; their games are not SEARCH-61 strength evidence.

