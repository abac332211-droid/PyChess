# SEARCH-61 Execution-Gate Review — 2026-12-26

**Repository:** `abac332211-droid/PyChess`  
**PR:** #74  
**Reviewed PR head:** `8228bb12fc71bddc72298dbdf8180b151d6f0a73`  
**Branch:** `benchmark/search-61-equal-resource-strength-2026-12-25`  
**Decision:** `HOLD — NO NEW STRENGTH TEST — NO MERGE`

## Purpose and relationship to prior reports

This is a concise execution-gate addendum. It does not replace or reproduce the previously archived adversarial audit, resource-equivalence reviews, or final forensic resource-behavior report. It records the subsequent implementation-readiness findings and the CI blocker that prevented code changes.

## Executive result

The execution review stopped before editing, committing, or pushing code. The required UCI/search changes match paths in `.github/workflows/search-61-resume-validation.yml`; its current automatic triggers include a real Fastchess Strict smoke job. Under the existing prohibition on Fastchess and new games, changing those code paths and pushing them is not safe until the workflow is explicitly separated or otherwise authorized.

The report supplied for this review states that local repository cloning failed because DNS could not resolve `github.com`. Accordingly, no new local unit tests or Fake UCI tests were run in that review. No claim of local test success is made here.

## Findings reported by the source reviewer

### 1. Direct benchmark command builder versus resumable runner

- `tools/benchmark_engine_ab.py::build_fastchess_command` reportedly emits `nodes=N` without `tc` for its Fixed Nodes mode, and `tc` without `nodes` for its Fixed Time mode.
- `tools/search61_resume_runner.py::_engine_config` reportedly always supplies a `tc` object (10 seconds plus 1 second increment) and additionally supplies `nodes=100000` in `fixed_nodes` mode.
- The multi-batch orchestrator reportedly uses the resumable configuration path. Therefore the direct command builder's separation does not establish that the resumable path is separated.

This is a source-review finding reported by the executor; no local reproduction or new test was performed in that review.

### 2. UCI parser and search termination

The executor reports that `pychess_engine/uci.py::parse_go` accepts node and clock inputs together and can produce both a finite node limit and a finite time budget. The reported Searcher implementation checks node and elapsed-time conditions, but does not expose a structured per-search termination result with a definitive reason.

The report also identifies an iteration-cost estimate in `search_with_pv` that can stop deepening before the nominal time budget expires. Its semantics must be explicitly represented and tested; it must not be silently conflated with an external stop or a node-limit termination.

### 3. Telemetry gaps

The executor reports that the current path does not produce a complete, independently correlated per-search record containing at least:

- final node count;
- monotonic elapsed time;
- explicit termination reason;
- search/game/ply identifiers;
- actual UCI `go` and stop/bestmove sequence;
- requested and effective engine options.

The resumable runner reportedly disables raw engine communication logging (`engine_coms=false`). Fastchess event data that selects the last score-bearing `info` line is not a substitute for the Searcher's final node counter or a structured termination record.

### 4. Fixed Time terminology

The executor distinguishes a clock control such as `tc=10+1` from a fixed per-move budget. If the intended protocol is fixed milliseconds per move, the specification must decide whether to use Fastchess `st=N` / UCI `go movetime N`, and must define the treatment of PyChess's Move Overhead (reported default: 30 ms). Do not label a variable clock allocation as fixed per-move time without an explicit definition.

## CI blocker — confirmed from the workflow file at the reviewed branch

The current `.github/workflows/search-61-resume-validation.yml` has automatic `push` and `pull_request` path filters that include core files such as:

- `pychess_engine/uci.py`;
- `tools/benchmark_engine_ab.py`;
- `tools/search61_resume_runner.py`;
- relevant tests;
- the workflow file itself.

The workflow contains a `fastchess-strict-smoke` job that downloads Fastchess and invokes `tools/benchmark_engine_ab.py` against the pinned Baseline and Candidate engines for a short smoke run. It is explicitly described by the workflow as not a strength measurement, but it still executes Fastchess and games; the current task prohibits that execution.

**Important scope distinction:** the documentation path `docs/reviews/**` is not among the displayed path filters in this workflow. This addendum therefore changes documentation only; it does not modify any code or workflow trigger path. This path review is limited to the named workflow and is not a claim that every repository workflow was exhaustively re-audited in this addendum.

## Actions taken and not taken

- No production code changed.
- No workflow changed.
- No Fastchess, game, benchmark, Elo, or SPRT run was initiated by this review.
- No local tests were run in the executor's environment.
- No prior evidence or historical artifact was modified.
- No changes were made to `main`, PR #72, or PR #73.
- PR #74 remains open, Draft, and unmerged.

## Decision required before implementation can resume

An explicit authorization is required to modify `.github/workflows/search-61-resume-validation.yml` so that functional unit tests and artifact restore validation remain automated while the Fastchess Strict smoke is removed from automatic `push`/`pull_request` execution and isolated behind a manual trigger. The manual Fastchess job must not be invoked under this task.

Without that authorization, do not edit the matched source paths, commit, or push a code patch. Continue to preserve the HOLD state.

## Next engineering sequence after authorization

1. Isolate Fastchess Strict smoke from automatic triggers, without invoking it.
2. Repair all configuration paths so Fixed Nodes and Fixed Time are mutually exclusive and validated fail-closed.
3. Add structured Searcher termination telemetry and final-node capture.
4. Add correlated UCI transcript/equivalent protocol logging and effective-option capture.
5. Add deterministic unit/Fake UCI tests only.
6. Re-audit all affected workflows against the final diff before any code push.
7. Obtain independent review and report evidence. A separate explicit decision is required before any strength experiment.

**Final state:** `HOLD — NO NEW STRENGTH TEST — NO MERGE`.

## 2026-12-27 implementation continuation — PR #74 only

**Baseline:** PR #74 remained Open/Draft at `770c7b95fb860835ffd12940cba72dcc7ce0eb94`. The candidate patch chain below was prepared for fast-forward review; the branch ref had not been moved when this note was authored.

**Candidate patch tip before this documentation commit:** `f3488774a205ebd44565e9778f05bbab9aa0c2f7`.

### Execution governance — BLOCKED administratively; hard-disabled in code

- Seven Fastchess execution workflows and the Strict smoke job now have job-level conditions beginning with `false &&`. Dispatch input strings and copied Artifacts cannot make these jobs run.
- The seven execution workflows remain `workflow_dispatch`-only. Safe `push` / `pull_request` tests and synthetic checkpoint/restore jobs remain active in `search-61-resume-validation.yml`.
- The shared concurrency group, `cancel-in-progress: false`, and `queue: max` are unchanged across all eight workflows.
- This is a temporary fail-closed gate, not an independent approval. No empty or unprotected GitHub Environment was added.
- Required owner action: create a real protected Environment (proposed `search61-independent-approval`), configure independent Required Reviewers, prevent self-review, restrict permitted deployment branches to the SEARCH-61 branch, and ensure no bypass actor can override the review. Attach it to each operational job and verify the effective settings before removing the hard-disable expression.
- The accessible repository ruleset still requires zero approving reviews and no Code Owner review; classic branch protection / Environment settings could not be read through the connected integration. Independent approval remains `BLOCKED`.

### Durable Runner Claims — fail-closed client; global guarantee BLOCKED

- Added `tools/search61_durable_claims.py`. Its request binds repository, experiment, operation, batch, Run ID/attempt, Harness SHA, command digest and final config digest. It requires HTTPS, blocks redirects, rejects HTTP 409 duplicates, validates the service response and supports checkpoint-bound resume requests.
- `search61_fastchess_gate.py` now refuses real Fastchess launch when the external service is missing. Runner-local `/tmp` claims and GitHub concurrency are not treated as global idempotency.
- Fake-store tests simulate two Run IDs racing for the same key, duplicate rejection, a new batch, exact-checkpoint resume and service failure. These are mocks only; they do not prove production persistence or cross-VM atomicity.
- Required external component: a shared durable transactional store with a unique constraint/conditional insert on operation key, persistent state transitions, fencing epochs, and no implicit claim deletion on Runner loss. The service must independently authenticate the GitHub workflow identity (prefer validated OIDC claims or independently verified GitHub Run metadata), rather than trust supplied `GITHUB_*` values or a shared secret alone. It must expose `/v1/claims` and `/v1/claims/resume` as implemented by the client.
- No backend endpoint/token was configured or deployed. Global idempotency and end-to-end resume authorization remain `BLOCKED`.

### Provenance — code binding added; live artifact verification NOT TESTED

- `verify_remote_provenance` now requires the expected `identity.harness_sha`; `commit_shas.harness_sha`, declared Run metadata and actual GitHub API `run.head_sha` must all match it.
- Repository, Run ID, branch, event, creation timestamp, Artifact-to-Run ownership, expiry and digest checks remain enforced.
- Tests use a mocked API and cover consistent binding plus wrong repository, wrong Artifact, wrong declared SHA and wrong live Run SHA. This is not a live GitHub provenance result.

### State-12 — adversarial matrix expanded; historical archive NOT TESTED

- Added isolated synthetic cases for middle-event deletion, duplicate event, reordering, event hash mutation, previous-hash mutation, injected/missing pairs, PGN result conflict after rehash, duplicate game ID, incomplete committed-batch evidence, and state counter tampering after rehash.
- Rebuild of the pair/game ledger from committed journal, batch data, PGN and NDJSON remains the verification source of truth. No historical summary was invented.
- No original State-12 evidence bundle was run through the verifier as part of this work. Historical verification remains `NOT TESTED`.

### UCI — completion/stop arbitration changed; safe test execution pending

- Searcher completion now commits `natural_completion` under the same lock used by `request_stop`. A later external Stop cannot set abort/superseded or overwrite the first stop reason.
- The simultaneous node/time policy is explicit: `node_limit` wins on the tick where both are due. Deterministic interleaving, simultaneous-limit and per-search reason-isolation tests were added.
- These tests have not yet executed on the candidate patch tip.

### FEN/EPD — adapters routed through shared identity; full matrix INCONCLUSIVE

- Fixed-Time now uses a named adapter that calls the shared resume parser with its real opening file.
- Multi-batch recovery compares replayed openings with the shared legal-EP identity.
- Crash-window probe validates the observed start FEN against its one pinned source EPD using the same identity policy.
- Synthetic adapter tests were added for Fixed-Time, recovery and crash-probe paths. `tools/benchmark_engine_ab.py` and `tests/test_engine_ab_benchmark.py` were not edited because they overlap PR #73.
- The full compatibility/recovery adapter matrix remains `INCONCLUSIVE` pending safe CI and completion of the static call-path inventory.

### Resource policy — final launch boundary hardened; live behavior NOT TESTED

- The central launch gate validates final JSON or direct CLI arguments before Popen. It enforces Candidate then Baseline, Fixed Nodes 100000 or Fixed Time 10+1, identical limits, concurrency 1, Threads 1, Hash 32 and OwnBook false.
- Competing node/time/st/depth/plies limits and unapproved CLI overrides are rejected.
- Config-file launches use a secure read-only snapshot, revalidate the exact bytes handed to the child, and bind the snapshot digest into the durable Claim.
- Synthetic tests cover valid/conflicting configs, option mutations, late overrides, snapshot immutability and pre-Popen rejection without the durable service.
- No Fastchess executable was downloaded or run. Live engine acceptance of these final settings remains `NOT TESTED`.

### CI, branch isolation and evidence

- The safe validation workflow includes the durable-claim unit test and path filters for the new client/test. Its Strict smoke job is hard-disabled; safe tests and synthetic artifact restore remain active.
- No workflow was manually dispatched; no Fastchess, games, benchmark, A/B, SPRT, Elo or 640-pair continuation was run.
- PR #73 remains separate. Its overlapping files `tools/benchmark_engine_ab.py` and `tests/test_engine_ab_benchmark.py` were not changed. PR #73's branch/head were not updated.
- PR #72 is merged at `46fb08640ad8aeb71535875b72ebea3f18b9b24b`. Its overlap with #74 is `.github/workflows/educational-arrows-mvp.yml`. No rebase or merge was performed; #74 was one commit behind this `main` head.
- No historical run Artifact, PGN, NDJSON, report or evidence digest was modified by this candidate patch chain.

### Gate status

| Gate | Status |
|---|---|
| Independent approval configuration | `BLOCKED` |
| Production durable Claim backend / independent Runner proof | `BLOCKED` |
| Run-to-Harness provenance logic | `PASS` — mock tests pending execution |
| State-12 adversarial coverage | `PASS` — synthetic tests pending execution; original archive `NOT TESTED` |
| UCI completion/stop arbitration | `PASS` — tests pending execution |
| Complete FEN/EPD adapter integration | `INCONCLUSIVE` |
| Final resource policy | `PASS` — static/synthetic only; live Fastchess `NOT TESTED` |
| Safe CI on candidate tip | `NOT TESTED` |

**Decision:** `HOLD — BLOCKERS REMAIN`. Do not merge and do not authorize strength measurement. First complete the full diff/workflow audit, fast-forward the reviewed patch chain to PR #74, and inspect safe CI on the resulting HEAD. Independent Environment approval and the external durable Claim backend remain separate blockers.

## 2026-12-28 execution handoff — live provenance, Claims design, and merge rehearsal

### Durable Claims decision

**BLOCKED — no production backend exists.** The existing Python module is an HTTPS client only; its atomic-store tests use an in-memory fake. It has no endpoint/token configured. A design comparison and implementation-ready PostgreSQL/OIDC/API contract is recorded in `docs/reviews/SEARCH_61_DURABLE_CLAIMS_BACKEND_DESIGN.md`. GitHub Git refs are retained only as a possible append-only audit mirror or create-once reservation primitive; branch protection and ref creation do not provide the complete lease/fencing lifecycle. The client does not fall back to local storage.

### Live GitHub Run/Artifact provenance

- Run `52155510532`: repository `abac332211-droid/PyChess`, event `pull_request`, Run attempt 1, branch `benchmark/search-61-equal-resource-strength-2026-12-25`, `head_sha=223955aca1c56b49c4889f5be19476fd2a12f7bb`, workflow ID `468838041`.
- Artifact `17994846022`: checkpoint, 27,614 bytes, SHA-256 `f7fc935843bcd16d15f72c15d05c2538e07646a8e079beb67efe5392a0ac22d5`.
- Artifact `17993089867`: restored checkpoint, 27,673 bytes, SHA-256 `65eec318d60e14cd3b789152687c94ee0ec48a897a25b8601793f861b55ee3fa`.
- GitHub API reports both Artifacts on the exact Run and same repository/head SHA. The binary archives were downloaded read-only; sizes, SHA-256 and ZIP integrity matched the API.
- Both archives are synthetic checkpoint/restore outputs: their `state.json` records 0 completed pairs, target 640, and uses the sentinel `identity.harness_sha=1111111111111111111111111111111111111111`, not the Run's Harness SHA. Therefore live API ownership/digest validation is distinct from content-to-experiment identity; do not use these artifacts as State-12 or strength evidence.
- `verify_remote_provenance()` has been extended to check optional Run attempt, Workflow ID/path, Artifact name/size and Artifact-associated Run/head SHA. A new read-only CI test calls the actual function against the live GitHub API for the pinned Run and both Artifacts. Its result is pending CI on the new PR head; no local live call is claimed because the executor cannot resolve `api.github.com` from its network.

### State-12

The historical verdict remains **NOT TESTED**. The three original Action Artifact ZIPs inspected previously contain 2, 22 and 32 completed pairs; Artifact 2 includes a Recovery report describing an intermediate 12-pair reconstruction, not an independent original `state.json` at 12. No historical evidence has been relabelled, reconstructed or modified. Adversarial unit fixtures remain synthetic tests only.

### Three-way merge rehearsal

- Base: `93b708047d84b58118b005876bbdef5f407c919a`.
- Main's governance-only commit before the #72 merge: `c9174588d193cd98e10ea580bfe3c9e194f521b9`.
- #72 merge commit/current main: `46fb08640ad8aeb71535875b72ebea3f18b9b24b`.
- Main is two commits ahead of the old #74 base; it changes `.github/workflows/educational-arrows-mvp.yml` plus merged application/browser files and governance documentation.
- A line-based three-way rehearsal for `.github/workflows/educational-arrows-mvp.yml` produced zero overlapping edit ranges. It preserved #72's 50-minute job timeout, single bounded Browser integration attempt and 45-minute process timeout, while retaining #74's manual-only TT/SEE authorization gates (default DENY). This is a static merge rehearsal, not a Git commit or GitHub mergeability result. No refs were moved.
- Recommendation: resolve the two-commit base lag through a reviewed merge/rebase only after independent review; apply the rehearsed workflow combination and rerun the safe YAML/governance/unit checks. Do not update #74's base or head as part of this handoff.

### Current CI at reviewed #74 HEAD `223955a`

All five GitHub Actions runs associated with the exact HEAD completed successfully:
- Push SEARCH-61 `52155506305`: resume tests, checkpoint artifact and separate-runner restore succeeded; Strict smoke skipped.
- PR SEARCH-61 `52155510532`: same three jobs succeeded; Strict smoke skipped.
- Search-depth PR `52155510544`: Python 3.11 and 3.12 functional suites succeeded; all Quiescence/full-search measurement jobs skipped.
- Educational-arrows PR `52155510535`: Python 3.11/3.12 and Browser integration/evidence succeeded; TT-history and SEE benchmarks skipped. Android release gate was also skipped in Python 3.11 as configured.
- Android PR `52155510548`: APK/emulator job succeeded.

No Fastchess smoke, real match, A/B, benchmark, SPRT/Elo, or 640-pair run completed. The newly added live-provenance CI test will be evaluated on the next safe CI head.

### PR and repository isolation

- #72 is merged at `46fb08640ad8aeb71535875b72ebea3f18b9b24b`.
- #73 is open/Draft/unmerged; its live head is to be recorded in the current PR metadata snapshot. It was not modified by this work.
- #78 is open/Draft/unmerged at `583ab9540b7d0716234cd09be160bf511cb99bfa`; it was not modified by this work.
- `main` remains at `46fb08640ad8aeb71535875b72ebea3f18b9b24b`.

**Decision remains HOLD.** This addendum does not claim backend readiness, live content identity, historical State-12 proof, or strength measurement completion.
