# PyChess — Independent Technical Audit: Quiescence Benchmark Validation

**Audit date:** 2026-12-18  
**Audit type:** Independent technical review by ChatGPT (tool-assisted; not a human reviewer sign-off)  
**Repository:** \`abac332211-droid/PyChess\`  
**Reviewed branch:** \`fix/quiescence-benchmark-validation\`  
**Reviewed HEAD:** \`50902ae57a63dfcb85367f4418b769968f77bbda\`  
**Base \`main\`:** \`4ecf8c6b91ff15398696d7a1c6604cfbfce88430\`  
**Validation run:** [Actions #50318076436](https://github.com/abac332211-droid/PyChess/actions/runs/50318076436)

## Executive decision

**PASS — READY FOR PULL REQUEST REVIEW. NOT APPROVED FOR MERGE.**

No blocking functional, security, or regression defect was identified in the branch diff reviewed here. The seven jobs in Actions run \`50318076436\` completed successfully on the exact reviewed HEAD. The four Full Search reports show complete requested-depth trials and matching search outputs; the Quiescence report shows matching scores, node counts, and restored positions for all 70 paired trials.

This approval is limited to the benchmark, tests, and workflow changes in this branch. It is not a proof of chess-engine correctness for all positions, not an Elo/playing-strength result, and not a human reviewer signature.

## 1. Immutable source and scope

The live GitHub refs at audit time were:

| Ref | SHA |
|---|---|
| \`fix/quiescence-benchmark-validation\` | \`50902ae57a63dfcb85367f4418b769968f77bbda\` |
| \`main\` | \`4ecf8c6b91ff15398696d7a1c6604cfbfce88430\` |

GitHub compare reports the branch as **17 commits ahead, 0 behind**, with the merge base equal to the audited \`main\` SHA. The branch diff against \`main\` contains five files:

1. \`.github/workflows/search-depth-benchmark.yml\`
2. \`tests/test_search.py\`
3. \`tests/test_search_depth_benchmark.py\`
4. \`tools/benchmark_quiescence_ab.py\`
5. \`tools/benchmark_quiescence_full_search_ab.py\`

The reviewed diff does **not** add or modify production engine modules. The production move-reuse optimization is already in \`main\` through PR #54; PR #54 was confirmed closed and merged on 2026-12-18 at 11:15:33 UTC. This branch adds validation evidence and test/benchmark infrastructure around that already-merged behavior.

No PR exists for the reviewed branch at audit time.

## 2. Static code review

### 2.1 Full Search harness

Reviewed \`tools/benchmark_quiescence_full_search_ab.py\`:

- Legacy uses a plain Python function calling \`position.legal_moves(True)\`; Reused uses the production \`_quiescence_moves\` path. The legacy path does not use a \`MagicMock\`.
- Each measured trial runs in a fresh Python subprocess with a fresh \`Position\` and transposition table.
- Both modes use the same FEN, requested depth, time budget, Hash size, synchronous single thread, single-PV setting, output capture, and search configuration.
- Execution order is alternated across repetitions.
- The search timer measures \`Searcher.search_with_pv\`; process startup is reported separately.
- \`TrackingSearcher\` counts depth only after the engine publishes a completed iteration. The audited engine path calls \`_print_info\` only for a completed iteration, and both modes use \`silent=False\`.
- Trial validation checks the worker error field, worker exit code, restored position state, depth values, best move, score, PV, nodes, elapsed time, NPS, and recorded settings.
- A trial with an error or invalid data cannot pass \`is_completed_requested_trial\`, even if \`completed_requested_depth\` was incorrectly set to true.
- Pair comparison explicitly checks Best Move, Score, PV, Nodes, and effective settings.
- The final status is fail-closed: incomplete trials, invalid data, configuration mismatches, or functional mismatches prevent \`PASS\`.

I verified the engine's current \`SearchConfig\` defaults against \`SEARCH_CONFIG_METADATA\`; they match on the audited revision.

### 2.2 Quiescence harness

Reviewed \`tools/benchmark_quiescence_ab.py\`:

- Legacy behavior is represented by a normal Python function invoking \`position.legal_moves(True)\`.
- The patch installation is outside the measured interval.
- Each mode receives a warmup; measured execution order is alternated.
- Each measured sample records score, nodes, elapsed time, NPS, and restoration status.
- Non-finite/non-positive elapsed values are rejected.
- The report identifies its RSS figure as a process high-water mark shared by the benchmark process, not per-mode/per-trial RSS.

The benchmark has 10 positions and seven paired repetitions per position.

### 2.3 Regression tests

Reviewed additions in \`tests/test_search.py\` and \`tests/test_search_depth_benchmark.py\`:

- Special-case positions include both sides' en-passant, quiet promotion, capture-promotion, check evasions, double check, and a high-branching position.
- Deterministic legal playout positions use fixed seeds.
- The tests compare filtered move identities and order between Legacy and Reused, quiescence score/node counts, shallow full-search Best Move/Score/PV, and position restoration.
- Full Search regression tests cover Nodes mismatch, an error combined with a true completion flag, exclusion of invalid rows from summaries, and mismatched effective settings.

The relevant regression tests appear in both Python 3.11 and Python 3.12 logs and passed.

### 2.4 Workflow and security

Reviewed \`.github/workflows/search-depth-benchmark.yml\`:

- Functional jobs run on Python 3.11 and 3.12.
- Test dependencies are installed from a hash-pinned requirements file.
- Workflow permissions are read-only (\`contents: read\`).
- Full Search uses 32 MB Hash, one thread, MultiPV 1, three repetitions per mode/position/depth, and depth-specific time budgets: 120 seconds (5/6), 600 seconds (7), and 1200 seconds (8).
- The Full Search job timeout is 140 minutes, above the aggregate practical runtime observed in the completed run.
- Raw JSON artifacts are uploaded even when a benchmark step fails, allowing incomplete results to be retained and inspected.
- The benchmark subprocess is invoked with an argument list rather than shell interpolation of user-provided content.

No high-severity security issue was identified in the reviewed workflow diff.

## 3. Actions run and functional validation

Actions run \`50318076436\` is \`completed / success\`, and its head SHA is the reviewed \`50902ae57a63dfcb85367f4418b769968f77bbda\`.

All seven jobs completed successfully:

| Job | Result |
|---|---|
| Functional tests — Python 3.11 | success |
| Functional tests — Python 3.12 | success |
| Full Search depth 5 | success |
| Full Search depth 6 | success |
| Full Search depth 7 | success |
| Full Search depth 8 | success |
| Quiescence-only Legacy vs Reused | success |

The functional logs show:

| Check | Python 3.11 | Python 3.12 |
|---|---:|---:|
| \`unittest discover\` | 449/449 | 449/449 |
| Engine selftest | 449/449; no skipped/failures/errors | 449/449; no skipped/failures/errors |
| Evaluation verification | 18/18 | 18/18 |
| Zobrist verification | 145 PASS | 145 PASS |
| Perft | all listed assertions passed | all listed assertions passed |

The Perft logs include the standard start position through depth 4 (20, 400, 8,902, 197,281), Kiwipete through depth 3 (48, 2,039, 97,862), and the other included positions. All reported nodes matched their expected counts.

## 4. Full Search raw report audit

I downloaded and parsed the four JSON artifacts, verified their JSON validity and their embedded \`environment.commit_sha\`, then checked all trial and pair rows.

| Depth | Artifact ID | Completed trials | Complete pairs | Output equality | Report status |
|---:|---:|---:|---:|---|---|
| 5 | 17237080884 | 12/12 | 6/6 | Best Move, Score, PV, Nodes, settings all equal | PASS |
| 6 | 17235753241 | 12/12 | 6/6 | Best Move, Score, PV, Nodes, settings all equal | PASS |
| 7 | 17237941277 | 12/12 | 6/6 | Best Move, Score, PV, Nodes, settings all equal | PASS |
| 8 | 17239390740 | 12/12 | 6/6 | Best Move, Score, PV, Nodes, settings all equal | PASS |

Across the 24 paired comparisons:

- 24/24 reached the requested depth on both paths.
- 24/24 matched Best Move.
- 24/24 matched Score.
- 24/24 matched PV.
- 24/24 matched Nodes.
- 24/24 matched effective settings.
- Zero worker errors.
- Zero invalid trial results.
- Zero warmup errors.
- Zero configuration mismatches.
- Zero functional mismatches.

Each depth includes three Legacy and three Reused measured trials for each of the two positions. Both execution orders are present.

### Paired median search times

Times are medians from the raw report rows. The percentage is \`(Legacy - Reused) / Legacy * 100\`.

| Depth | Position | Legacy median | Reused median | Time reduction |
|---:|---|---:|---:|---:|
| 5 | Opening | 0.381655 s | 0.377761 s | 1.02% |
| 5 | Kiwipete | 34.721611 s | 33.873924 s | 2.44% |
| 6 | Opening | 1.889835 s | 1.857963 s | 1.69% |
| 6 | Kiwipete | 100.185609 s | 97.047825 s | 3.13% |
| 7 | Opening | 2.406329 s | 2.353903 s | 2.18% |
| 7 | Kiwipete | 197.158509 s | 191.387053 s | 2.93% |
| 8 | Opening | 6.373769 s | 6.294739 s | 1.24% |
| 8 | Kiwipete | 326.949104 s | 316.108340 s | 3.32% |

The runner CPU model differs between depth jobs. Therefore, cross-depth absolute timings should not be compared as if they came from a single controlled machine. The valid comparison is Legacy versus Reused inside each depth job, where both paths run on the same runner and use the same settings.

The observed medians are favorable in all eight depth/position combinations, but three repetitions are descriptive evidence, not statistical proof of a durable speedup.

## 5. Quiescence raw report audit

Artifact ID: \`17236716708\`

- Embedded SHA: \`50902ae57a63dfcb85367f4418b769968f77bbda\`.
- 10 positions.
- 7 repetitions per mode per position.
- 70 paired measurements.
- 70/70 equal scores.
- 70/70 equal node counts.
- 70/70 confirm both position states restored.
- All elapsed-time samples are finite and positive.
- No functional mismatches.
- Report status: \`PASS\`.

The arithmetic mean of the ten per-position elapsed-time reductions is **3.23%** (unweighted). Results are not uniformly positive: 8/10 positions improved, one was effectively neutral (-0.055%), and one regressed by approximately 5.66%. The benchmark must not be described as faster in every position.

The process peak RSS is **30,539,776 bytes**. The report correctly states that this is one process high-water mark shared by the benchmark's two modes, not a separate memory measurement for Legacy and Reused.

## 6. Findings and recommendations

### Blocking findings

**None identified in the reviewed branch diff.**

### Non-blocking follow-ups

1. **P2 — Derive search configuration metadata from the actual object.**  
   \`SEARCH_CONFIG_METADATA\` is a hand-maintained copy of the current \`SearchConfig()\` defaults. Those values match today, and the current reports are valid. In a future change, however, the defaults could change while the benchmark continues to report the copied constants. Prefer deriving the recorded configuration from the instantiated object (for example, using dataclass serialization) and compare that actual configuration across modes.

2. **P2 — Do not overstate performance significance.**  
   Full Search uses three repetitions per mode/position/depth, and Quiescence uses seven. There are no confidence intervals, significance tests, SPRT, Elo match results, or strength calibration in this run. The data supports functional equivalence in the tested sample and a favorable descriptive timing signal; it does not establish Elo gain or universal performance improvement.

3. **P3 — Action runtime maintenance.**  
   GitHub logs warn that the currently referenced \`actions/checkout@v4\`, \`actions/setup-python@v5\`, and \`actions/upload-artifact@v4\` use the deprecated Node 20 runtime and are being forced onto Node 24. This did not fail this run. Update action versions/pinning in a separate maintenance change, rather than mixing it with the benchmark correctness work.

4. **Scope limitation — Browser and Android are not exercised by this workflow.**  
   This branch adds benchmark and test infrastructure, not browser or Android application code. The present pass should not be represented as a fresh browser/Android integration certification.

## 7. Artifact provenance

The ZIP artifacts downloaded from run \`50318076436\` have these SHA-256 digests:

| Report | Artifact ID | ZIP SHA-256 |
|---|---:|---|
| Full Search depth 5 | 17237080884 | \`edd71d91f4223eec8a15dc2d6cb4a2f03f1971382f87241d2f62a11ee51252fb\` |
| Full Search depth 6 | 17235753241 | \`b1145d03f4bf06a2b4cebf2fb7a24d642fbad79bd87bcc0f748ab6aa45d74217\` |
| Full Search depth 7 | 17237941277 | \`304892a7a0d3d16386eb4dedbed53081f2d9909044617225070304738860703a\` |
| Full Search depth 8 | 17239390740 | \`1d8fbc72036f7f0ac6f7d3e575b8ba73b4d79d058202bdf008212e25b1a797f3\` |
| Quiescence | 17236716708 | \`aa5b453a6c81049aa876581cc0068db7b90d9ef89cdc91d5ab2c7831c4027331\` |

Every JSON report embeds the same reviewed source SHA: \`50902ae57a63dfcb85367f4418b769968f77bbda\`.

## 8. Repository safety and final disposition

At audit time:

- \`main\` remained \`4ecf8c6b91ff15398696d7a1c6604cfbfce88430\`.
- The audited benchmark branch remained \`50902ae57a63dfcb85367f4418b769968f77bbda\`.
- PR #54 remained closed and merged as previously recorded.
- No PR for \`fix/quiescence-benchmark-validation\` was found.
- This audit does not create a PR or authorize a merge.

**Final technical disposition: PASS / READY FOR PR REVIEW.**

This is a model-assisted technical audit, not a human signature or a guarantee that all chess positions and all runtime environments are correct. PR creation and merge remain separate user-controlled decisions.
