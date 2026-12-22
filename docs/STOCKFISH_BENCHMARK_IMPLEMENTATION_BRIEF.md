# PyChess vs Stockfish 19 Benchmark — Implementation Brief

**Status:** implementation specification only. This document does not authorize running real matches, executing a benchmark, or changing application strength levels.

**Revision note:** This revision clarifies the agreed confirmatory estimand, paired scoring, Stockfish 19 configuration, UCI lifecycle, data provenance, equivalence testing, and handoff evidence. It does not authorize any GitHub write operation or real-engine experiment.

## 1. Objective

Implement a reproducible, auditable benchmark framework for evaluating the existing PyChess strength levels against Stockfish 19, plus direct comparisons between selected PyChess levels. Preserve the application's current behavior and the original definitions of all strength levels.

The purpose is to measure and report outcomes honestly. A result may indicate superiority, no demonstrated superiority, or insufficient evidence. The project is successful when the protocol is executed correctly and its conclusions are statistically defensible—not only when a preferred engine wins.

## 2. Scope and authorization boundary

### Authorized implementation work

- Inspect the complete repository and its existing engine architecture.
- Prepare a local, reviewable patch and complete diff.
- Add unit tests and integration tests using mock/fake UCI engines only.
- Test protocol parsing, move legality handling, failure paths, record integrity, process cleanup, and reproducibility.
- Run synthetic statistical simulations and validate their implementation.
- Produce documentation, test logs, simulation outputs, and a limitations report.

### Not authorized without separate, explicit approval

- Starting real PyChess-versus-Stockfish games.
- Running any real-engine benchmark or benchmark workflow.
- Dispatching, enabling, or rerunning GitHub Actions for benchmark execution.
- Creating a branch or pull request, merging changes, or uploading implementation/code/test artifacts to GitHub.
- Changing the application's existing strength-level definitions or runtime behavior.

The existing brief may be stored in the repository for implementers to read. That permission is limited to the documentation file and does not authorize uploading code, patches, datasets, logs, or other artifacts. Any future replacement of this document on GitHub requires separate explicit approval.

## 3. Confirm the repository before editing

1. Obtain and inspect a complete repository checkout, including tests, configuration, engine bridge, and relevant historical benchmark implementation.
2. Identify the current default branch and the exact baseline commit used for local work. Record the working-tree status before editing.
3. Map how PyChess levels are configured and invoked. Verify every setting against the actual source; do not rely on historical notes as proof.
4. Record the original definitions and behavior of all five levels. Levels 1 and 2 remain exploratory; levels 3, 4, and 5 are the only levels in confirmatory comparisons.
5. Review historical benchmark code and retain only components whose correctness is demonstrated by inspection and tests.
6. If a complete, coherent checkout is unavailable, stop. Do not create a patch against isolated snippets or claim repository-level tests passed.
7. If Git metadata is absent, record the baseline commit as unavailable; do not infer a commit from an archive name, folder name, or documentation commit.

## 4. Confirmatory comparisons

Keep the following five comparisons separate and give each its own conclusion:

### A. PyChess versus Stockfish 19

- PyChess level 3 vs Stockfish 19
- PyChess level 4 vs Stockfish 19
- PyChess level 5 vs Stockfish 19

### B. Direct PyChess progression comparisons

- PyChess level 3 vs level 4
- PyChess level 4 vs level 5

### C. Exploratory sensitivity experiments

Any alternative Nodes, Movetime, depth, MultiPV, or other budget/configuration experiments must be labeled exploratory and reported separately. They must not be pooled into, substituted for, or used to alter the confirmatory conclusions about the original PyChess levels.

Levels 1 and 2 are exploratory only and are excluded from confirmatory claims. Do not redefine or tune any original level as part of this work.

Each of the five confirmatory comparisons receives its own conclusion. The benchmark need not show all five hypothesized advantages to be methodologically successful.

## 5. Pairing, openings, sample sizes, and primary outcome

### Opening design

- Use the same fixed opening positions and deterministic ordering for all comparisons to which they apply.
- Plan sequential sample sizes of 20, 40, and 60 opening pairs.
- An opening pair consists of two games from the same initial position, with colors reversed between the games. The pair—not either individual game—is the independent analysis unit.
- Use a fixed corpus of at least 60 positions. Each position must have a stable ID, canonical FEN, provenance or documented generation method, legality validation, duplicate/near-duplicate review, deterministic ordering, and a SHA-256 digest.
- Store the exact opening-set snapshot and digest with every run. Do not silently replace, reorder, or regenerate positions during a confirmatory run.
- Do not assume 60 pairs are automatically sufficient. If evidence remains inadequate, report the result as inconclusive. Do not change practical margins, hypotheses, or decision thresholds after inspecting outcomes.

### Primary outcome for PyChess vs Stockfish 19

Score PyChess from its own perspective in each game: win = 1, draw = 0.5, loss = 0. For opening pair *i*, define the paired score as:

`S_i = (PyChess score in color assignment 1 + PyChess score in color assignment 2) / 2`.

The primary estimand for each PyChess level is the mean of `S_i` over the analyzed opening pairs. Report the estimate, uncertainty interval, number of complete pairs, and missing/incomplete pair accounting.

### Primary outcome for direct PyChess comparisons

For each game, score the higher-numbered level from its own perspective (win = 1, draw = 0.5, loss = 0). For each opening pair, calculate each level's average score across the two color-reversed games, then define:

`D_i = (higher-level average score across the pair) - (lower-level average score across the pair)`.

The paired difference ranges from -1 to +1. The confirmatory effect is the mean of `D_i` across opening pairs. Positive values favor the higher-numbered level. Keep the sign convention fixed in all code, tables, confidence intervals, and reports.

Do not treat the two color-reversed games as independent observations. The analysis, bootstrap resampling, and uncertainty calculations must resample opening pairs as clusters.

### Incomplete pairs

A pair with either constituent game incomplete is excluded from the primary paired analysis and counted transparently. Before any real benchmark is separately authorized, specify a maximum incomplete-pair allowance and a missingness sensitivity plan. A 5% allowance is only a candidate discussed for planning; it is not an approved or validated threshold. Do not convert missing games or pairs into draws.

## 6. Statistical protocol requirements

### Superiority

There are five confirmatory hypotheses and three planned looks (20/40/60 complete opening pairs). Control family-wise type-I error across all five hypotheses and all planned looks.

A family-wise alpha of 0.05 is the overall target. Bonferroni allocation across 15 hypothesis-look opportunities (0.05/15 per opportunity) is a permissible conservative candidate, but it is not automatically the final method. Any alternative alpha-spending or sequential procedure must be fully specified and validated before real data collection.

Before freezing the procedure, specify:

1. The exact paired estimand, test statistic, null and alternative hypotheses, one- or two-sided tail, and assumptions.
2. The alpha allocation or spending function, decision boundaries at each look, and whether any hypothesis may stop independently.
3. The handling of incomplete pairs, ties, censored games, and any exclusions.
4. The confidence interval method consistent with the sequential design and multiplicity procedure.
5. The exact rules for stopping for success, futility, or insufficient evidence. No unplanned interim looks are permitted.
6. The full simulation design and acceptance criteria for empirical error control and operating characteristics.

Simulate the complete decision procedure under the global null and relevant partial-null configurations. Include dependence among comparisons caused by shared engines, openings, and game outcomes. Report Monte Carlo standard errors or confidence intervals. Do not present a simulated error rate as a theoretical guarantee; distinguish method-based guarantees from diagnostic simulation evidence.

### Equivalence

Equivalence is a separate, additional conclusion for the two adjacent-level comparisons only:

- PyChess 3 vs 4
- PyChess 4 vs 5

Use TOST or a mathematically equivalent procedure based on the same pre-specified paired estimand. Do not infer equivalence from a nonsignificant superiority test or from a confidence interval merely containing zero.

No equivalence margin is approved by this brief. In particular, ±0.05, ±0.075, and ±0.10 are not approved defaults. A practical margin must be justified independently using chess-engine relevance and documented before outcomes are examined; it must not be selected to increase power or obtain a desired conclusion. If no defensible margin can be established, do not issue an equivalence conclusion.

Pre-specify the equivalence family, its type-I error allocation, and multiplicity handling across both equivalence comparisons. State whether equivalence is tested only at the 60-pair look or sequentially; this is a design decision that must be justified and validated, not assumed. Control the error rate for the actual decision procedure.

### Simulation reproducibility

Synthetic simulations must include:

- Source code and exact command line.
- Fixed and reported random seeds.
- Number of replications per scenario.
- Explicit data-generating assumptions and parameter grid.
- Monte Carlo standard errors or confidence intervals.
- Null error control, partial-null/FWER behavior, power, equivalence operating characteristics, and stopping behavior.
- Sensitivity checks for bounded and non-normal outcomes, variance misspecification, dependence/correlation, effect sizes, incomplete pairs, and alternative missingness mechanisms.
- Saved machine-readable results and a reproducible summary report.
- Independent review or a second implementation/check of key simulation calculations where practical.

Previously circulated numerical power tables are planning claims only until their generating code is rerun, reviewed, and independently checked. Do not copy them into a final report as validated results without reproducible evidence.

## 7. Engine configuration and comparison interpretation

### Stockfish 19 confirmatory configuration

For every confirmatory PyChess-versus-Stockfish game, use and record these settings:

- Engine: Stockfish **19** only; reject any other version.
- `Threads = 1`
- `Hash = 256` MB
- `Ponder = false`
- `UCI_LimitStrength = false`
- Do not set or use `UCI_Elo`.
- Search budget: `go movetime 1000` (1,000 milliseconds) for each Stockfish move.

The implementation must verify the engine identity reported through UCI and verify the exact executable artifact by SHA-256 before a future real run. Record the executable path, file size, SHA-256, reported engine name/version, and verification result in the manifest. A filename alone is not proof of version. If Stockfish 19 identity or executable integrity cannot be verified, do not run the confirmatory comparison.

Send the options through UCI and record the exact commands and acknowledgements. UCI does not provide a universal read-back mechanism for every option; do not claim a setting was read back unless the engine actually provides evidence. Record the configured request and the available acknowledgement separately.

### PyChess configuration and fairness

- Use the original PyChess level 3, 4, and 5 configurations exactly as implemented in the verified baseline.
- Record the actual depth, MultiPV, time/resource limits, and relevant configuration values observed in source and runtime logs.
- Do not modify original level profiles to make them appear more comparable to Stockfish.
- The Stockfish 1,000 ms per-move budget does not imply equal computational resources, equal search effort, or equal thinking budgets between engines. State this limitation prominently in every report.
- Any alternative resource-matching experiment is exploratory, separately identified, and excluded from confirmatory conclusions.

Use a separate Stockfish process from PyChess. Do not share engine processes, hash tables, or mutable search state between opponents.

## 8. Engine process and UCI requirements

Use PyChess through its existing engine integration path and Stockfish as a separate UCI process. Prefer benchmark-specific orchestration; do not change the normal application engine bridge unless inspection and tests demonstrate that an extension is necessary and the change is separately reviewed for behavior preservation.

The expected UCI lifecycle must be explicit and tested:

1. Start the process and capture stdout/stderr without blocking the application.
2. Send `uci`; wait for `uciok` within a bounded startup timeout.
3. Send required `setoption` commands; record each command and any acknowledgement available.
4. Send `isready`; wait for `readyok` within a bounded readiness timeout.
5. Send `position` with the correct start position/FEN and move history.
6. Send `go movetime 1000` for Stockfish confirmatory moves; collect output until a valid `bestmove` is received or the operation times out.
7. Validate the move against the current position before applying it. Handle `bestmove 0000` and other terminal/no-legal-move conditions explicitly according to the position state.
8. If a search must be cancelled, send `stop` and handle the resulting response safely; do not mistake a stale `bestmove` from an earlier search for the current search result.
9. On completion or failure, send `quit` where possible, terminate if necessary, and wait/reap the process. Escalate termination after a bounded grace period.

The implementation must correctly handle fragmented, delayed, coalesced, and multi-line output; it must not assume one response per read. It must also handle:

- Process death during initialization or search.
- Startup/readiness/search timeout and hangs.
- Missing or malformed `uciok`, `readyok`, or `bestmove`.
- Illegal bestmove and invalid/no-move responses.
- Broken pipes, EOF, partial lines, and abrupt disconnection.
- Repeated failures and bounded retry policy.
- Application cancellation or shutdown while a subprocess is active.
- Cleanup of all child processes, file handles, pipes, and temporary resources.

Do not continue a game after restarting an engine. Mark the game/pair incomplete according to the failure rules. Tests must demonstrate that no orphan engine process remains after success, exception, timeout, cancellation, or repeated failure.

## 9. Game records, manifest, and failure semantics

### Per-game record

Each game record should include at minimum:

- Run ID, comparison ID, opening ID, pair ID, game ID, and color assignment.
- Baseline repository commit (or explicit unavailable status) and working-tree status.
- Engine names, versions, executable identities, SHA-256 values, level/configuration identifiers, and requested options.
- Initial FEN and complete UCI move sequence.
- Result, termination reason, ply count, and completion status.
- Search-time/resource measurements where available.
- Process identifiers and raw-log references.
- Error category and diagnostic detail for failures.
- Record schema/version and integrity/checksum information.

### Run manifest

A run manifest must bind together:

- Run ID, timestamp, software/runtime versions, OS/platform, and exact source commit.
- Working-tree state and patch identity.
- Stockfish 19 executable identity and SHA-256, plus UCI-reported identity.
- PyChess engine/configuration identity and original level settings.
- All UCI options, move-time settings, and relevant environment variables.
- Opening corpus source/version, exact snapshot, count, ordering, and SHA-256.
- Statistical protocol version, hypothesis definitions, planned looks, alpha procedure, equivalence decisions/margins if any, and simulation code/version.
- Output artifact inventory and SHA-256 checksums.

### Logs and replayable analysis

- Capture timestamped raw UCI input and output for each engine process, including startup, options, readiness, position, search, stop, and shutdown commands/responses.
- Store per-game JSONL records and PGN where a legal game record exists.
- Preserve diagnostic logs for incomplete games.
- Analysis must be reproducible from saved records without launching engines or replaying games. Separate data collection from analysis.
- Include checksums for source inputs and generated outputs. A checksum proves byte identity, not correctness; state that distinction.

### Failure statuses

Use explicit statuses such as:

`completed`, `engine_start_failed`, `engine_timeout`, `engine_crashed`, `missing_bestmove`, `illegal_bestmove`, `match_interrupted`, `max_plies_censored`, `protocol_error`, and `record_integrity_error`.

An interrupted, failed, censored, or incomplete game must never be silently converted into a draw. A pair with an incomplete constituent game is excluded from the primary paired analysis and counted transparently in the flow/accounting report. Define sensitivity analyses for missingness before any real benchmark is authorized.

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

A future separately authorized benchmark run should produce a manifest, opening-set snapshot, per-game JSONL, PGN, analysis output, human-readable report, checksums, and raw UCI logs. These artifacts must not be generated by the current implementation-only authorization through real-engine matches.

## 11. Required testing layers

Keep these layers explicitly distinct:

1. **Unit tests:** deterministic tests without launching real chess engines.
2. **Integration tests:** fake/mock UCI processes only.
3. **Protocol validation:** future activity using real engines, requiring separate authorization.
4. **Statistical simulation:** synthetic data only; no engine games.

Mock UCI tests must cover successful handshake and search as well as fragmented/coalesced messages, startup/search hangs, process death at initialization and search, missing responses, malformed output, illegal moves, broken pipes, cancellation, repeated failures, stale bestmove handling, restart prohibition within a game, and process cleanup/reaping.

Passing one layer does not establish that another layer passed. Mock-engine tests do not validate real Stockfish protocol behavior, and statistical simulations do not validate the engine harness. Report exact commands, test counts, failures, skips, timeouts, and logs. Never report a test as passed unless its execution output is available.

## 12. Final handoff checklist

The implementer must provide:

- Complete local patch and full diff.
- List of added, changed, and deleted files.
- Repository baseline commit and working-tree status; state explicitly if Git metadata is unavailable.
- Evidence that original PyChess level definitions and normal application behavior were not changed.
- Exact test commands, outcomes, and logs, with unit/integration/protocol/simulation layers separated.
- Statistical simulation source, seeds, commands, assumptions, replications, outputs, and Monte Carlo uncertainty.
- Explanation and validation of multiplicity, sequential looks, stopping decisions, and equivalence-family handling.
- Evidence for paired scoring, opening-set integrity, process cleanup, move legality, record integrity, and failure handling.
- Manifest schema and demonstration that analysis can be rerun from saved synthetic/mock records without launching engines.
- Risks, assumptions, limitations, and tests not performed.
- Clear separation between verified facts, design decisions, proposals, and unresolved items.
- SHA-256 checksums for the delivered patch, diff, and report artifacts.

Do not describe the patch as production-ready unless the relevant evidence supports that claim. Do not claim a test, simulation, protocol check, or benchmark ran unless its execution and outputs are available for review. No real matches, real benchmark, GitHub workflow, branch, pull request, merge, or upload is authorized by this brief.
