# PyChess vs Stockfish 19 Benchmark — Implementation Brief

**Status:** implementation specification only. This document does not authorize running real matches, executing a benchmark, or changing application strength levels.

## 1. Objective

Implement a reproducible, auditable benchmark framework for evaluating the existing PyChess strength levels against Stockfish 19, plus direct comparisons between selected PyChess levels. Preserve the application's current behavior and the original definitions of all strength levels.

The purpose is to measure and report outcomes honestly. A result may indicate superiority, no demonstrated superiority, or insufficient evidence. The project is successful when the protocol is executed correctly and its conclusions are statistically defensible—not only when a preferred engine wins.

## 2. Scope and authorization boundary

### Authorized implementation work

- Inspect the complete repository and its existing engine architecture.
- Prepare a local, reviewable patch.
- Add unit tests and integration tests using mock/fake UCI engines only.
- Test protocol parsing, move legality handling, failure paths, record integrity, process cleanup, and reproducibility.
- Run synthetic statistical simulations and validate their implementation.
- Produce documentation, a complete diff, test logs, and a limitations report.

### Not authorized without separate, explicit approval

- Starting real PyChess-versus-Stockfish games.
- Running any benchmark or benchmark workflow.
- Dispatching or enabling GitHub Actions for benchmark execution.
- Creating a branch or pull request, merging changes, or uploading implementation/code/test artifacts to GitHub.
- Changing the application's existing strength-level definitions or runtime behavior.

This brief itself may be stored in the repository for implementers to read. That permission is limited to this documentation file; it does not authorize uploading code, patches, datasets, logs, or other files.

## 3. Confirm the repository before editing

1. Obtain and inspect a complete repository checkout, including tests, configuration, engine bridge, and relevant historical benchmark implementation.
2. Identify the current default branch and baseline commit.
3. Map how PyChess levels are configured and invoked. Verify every proposed setting against the actual source; do not rely on historical notes as proof.
4. Review the historical benchmark implementation and retain only components whose correctness is demonstrated.
5. If a complete, coherent checkout is unavailable, stop. Do not create a patch against isolated snippets or claim repository-level tests passed.

## 4. Confirmatory comparisons

Keep three result families separate:

### A. PyChess versus Stockfish 19

- PyChess level 3 vs Stockfish 19
- PyChess level 4 vs Stockfish 19
- PyChess level 5 vs Stockfish 19

### B. Direct PyChess progression comparisons

- PyChess level 3 vs level 4
- PyChess level 4 vs level 5

### C. Exploratory sensitivity experiments

Budget and configuration sensitivity experiments must be reported separately. They must not be pooled into, or used to alter, the confirmatory conclusions.

Levels 1 and 2 are exploratory only and are excluded from confirmatory claims.

Each of the five confirmatory comparisons receives its own conclusion. The benchmark need not show all five hypothesized advantages to be considered methodologically successful.

## 5. Pairing, openings, and sample-size plan

- Use paired opening positions and preserve the same opening set and ordering across the engines/levels being compared.
- Plan sequential sample sizes of 20, 40, and 60 opening pairs.
- An opening pair consists of the two color-reversed games from the same opening position, where the protocol calls for both colors.
- Analyze at the opening-pair level; do not treat the two games as independent observations.
- Do not assume 60 pairs are automatically sufficient. If evidence remains inadequate, report the result as inconclusive. Do not change the practical margin or decision thresholds after inspecting results.
- Set and justify an a-priori limit for incomplete pairs before any real benchmark is authorized. A 5% limit has been discussed as a candidate, not approved as a validated threshold.

The opening corpus must contain at least 60 fixed positions, each with a stable ID, FEN, provenance or generation method, legality validation, duplicate/near-duplicate review, deterministic ordering, and SHA-256 digest.

## 6. Statistical protocol requirements

### Superiority

There are five confirmatory hypotheses and three planned looks (20/40/60 pairs). Control family-wise type-I error across the full family and sequential looks.

Bonferroni over 15 hypothesis-look opportunities is a candidate conservative approach, not an automatically accepted final design. Before adoption:

1. Specify the exact test statistic, tail, alpha allocation, stopping boundaries, and handling of missing pairs.
2. Simulate the complete decision procedure under the global null and relevant partial-null configurations.
3. Include dependence among comparisons caused by shared engines, openings, and game outcomes.
4. Verify empirical family-wise error control, Monte Carlo uncertainty, and operating characteristics.
5. Compare alternative valid procedures if they offer a clearer or more efficient design without compromising error control.

Do not present a simulated error rate as a theoretical guarantee. Explain which guarantee comes from the method and which evidence is only diagnostic simulation.

### Equivalence

Equivalence is a separate conclusion, not the interpretation of a nonsignificant superiority test.

- Candidate comparisons: PyChess 3 vs 4 and PyChess 4 vs 5.
- TOST is a candidate method.
- No equivalence margin (including ±0.05, ±0.075, or ±0.10) is approved.
- A margin must be justified independently by practical chess-engine relevance, not selected to improve power.
- If no defensible practical margin can be established, do not issue an equivalence conclusion.
- Pre-specify multiplicity handling for the equivalence family.
- Do not claim equivalence merely because a confidence interval includes zero or a superiority test is nonsignificant.

The proposed restriction of equivalence decisions to the 60-pair look remains a design choice to validate, not an established fact.

### Simulation reproducibility

Synthetic simulations must include:

- Source code and exact command line.
- Fixed and reported random seed.
- Number of replications per scenario.
- Explicit data-generating assumptions and parameter grid.
- Monte Carlo standard errors or confidence intervals.
- Tests of null error control, power, equivalence operating characteristics, and stopping behavior.
- Sensitivity checks for bounded/non-normal outcomes, variance misspecification, dependence, and incomplete pairs.

Previously circulated numerical power tables are planning claims only until their generating code is rerun, reviewed, and independently checked. Do not copy them into a final report as validated results without reproducible evidence.

## 7. Engine configuration and fairness

All engine settings must be verified against the actual repository and engine versions before being finalized.

Candidate Stockfish settings discussed for a future protocol include Threads=1, Hash=256 MB, Ponder=false, UCI_LimitStrength=false, no UCI_Elo restriction, and a fixed per-move time budget. These are proposals—not approved facts or proof of equal computational budgets.

PyChess may use its existing level-specific depth/MultiPV profiles. Do not modify those profiles as part of benchmark implementation. Document clearly that comparing the original engine configurations does not imply equal search budgets.

For every game, record the requested engine configuration and the evidence that commands were sent and acknowledged. UCI does not provide a universal read-back mechanism for all options; do not claim settings were read back unless the engine actually provides that evidence.

## 8. Engine process and UCI requirements

- Use PyChess through its existing engine integration path.
- Run Stockfish as a separate UCI process.
- Do not share engine processes, hash tables, or mutable search state between opponents.
- Parse UCI streams correctly; wait for `uciok`, `readyok`, and `bestmove` as applicable.
- Handle fragmented, delayed, and multiple-line output; do not assume one response per read.
- Validate every returned move against the current position before applying it.
- Capture timestamped raw UCI input/output logs.
- Record process identifiers and engine versions.
- Do not resume an interrupted game after restarting an engine; mark it invalid/incomplete.
- Ensure all subprocesses are terminated and reaped on normal completion, exceptions, timeout, and cancellation.
- Add tests for hangs, crashes, malformed output, missing bestmove, illegal moves, and cleanup.

Do not extend the production EngineBridge unless tests demonstrate that an extension is necessary. Prefer benchmark-specific orchestration that does not change normal application behavior.

## 9. Game records and failure semantics

Each game record should include, at minimum:

- Run ID, comparison ID, opening ID, pair ID, game ID, and color assignment.
- Engine names, versions, level/configuration identifiers, and requested options.
- Initial FEN and complete UCI move sequence.
- Result, termination reason, ply count, and completion status.
- Search-time/resource measurements where available.
- Process identifiers and log references.
- Error category and diagnostic detail for failures.

Use explicit statuses such as:

`completed`, `engine_start_failed`, `engine_timeout`, `engine_crashed`, `missing_bestmove`, `illegal_bestmove`, `match_interrupted`, `max_plies_censored`, `protocol_error`, and `record_integrity_error`.

An interrupted, failed, censored, or incomplete game must never be silently converted into a draw. A pair with an incomplete constituent game is excluded from the primary paired analysis and counted transparently in the flow/accounting report. Define sensitivity analyses for missingness before the real benchmark is authorized.

## 10. Suggested deliverables

The implementation may use a structure similar to the following, adapted to the actual repository:

```text
tools/
  benchmark_stockfish_levels.py
  stockfish_benchmark/
    __init__.py
    config.py
    uci.py
    engine_runner.py
    match_runner.py
    openings.py
    records.py
    analysis.py
    sequential.py
    manifest.py
    reporting.py
tests/
  test_stockfish_benchmark_config.py
  test_stockfish_uci.py
  test_stockfish_match_runner.py
  test_stockfish_records.py
  test_stockfish_analysis.py
  test_stockfish_sequential.py
  test_stockfish_reproducibility.py
docs/
  STOCKFISH_LEVEL_BENCHMARK.md
  STOCKFISH_STATISTICAL_PROTOCOL.md
data/
  benchmark_openings.json
```

The exact file layout is not mandatory. Avoid unnecessary dependencies and avoid duplicating existing project abstractions.

A future authorized benchmark run should produce a manifest, opening-set snapshot, per-game JSONL, PGN, analysis output, human-readable report, checksums, and raw UCI logs. These artifacts must not be generated by the current implementation-only authorization.

## 11. Required testing layers

Keep these layers explicitly distinct:

1. **Unit tests:** deterministic tests without launching real chess engines.
2. **Integration tests:** fake/mock UCI processes only.
3. **Protocol validation:** separate future activity using real engines, requiring separate authorization.
4. **Statistical simulation:** synthetic data only; no engine games.

Passing one layer does not establish that another layer passed. In particular, mock-engine tests do not validate real Stockfish protocol behavior, and statistical simulations do not validate the engine harness.

## 12. Final handoff checklist

The implementer must provide:

- Complete local patch and full diff.
- List of added, changed, and deleted files.
- Repository baseline commit and working-tree status.
- Exact test commands, outcomes, and logs.
- Statistical simulation source, seed, commands, outputs, and Monte Carlo uncertainty.
- Explanation of multiplicity and sequential stopping decisions.
- Evidence for process cleanup, move legality, record integrity, and failure handling.
- Risks, assumptions, limitations, and tests not performed.
- Clear separation between verified facts, design proposals, and unresolved decisions.

Do not describe the patch as production-ready unless the relevant evidence supports that claim. Do not claim a test, simulation, protocol check, or benchmark ran unless its execution and outputs are available for review.
