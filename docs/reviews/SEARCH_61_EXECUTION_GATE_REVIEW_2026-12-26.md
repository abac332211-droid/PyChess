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
