# SEARCH-61 — Final Forensic Resource-Behavior Report

**Project:** PyChess  
**Repository:** `abac332211-droid/PyChess`  
**Report date:** 2026-12-26  
**Decision:** `HOLD — NO NEW STRENGTH TEST — NO MERGE`  
**Classification:** `MIXED RESOURCE BEHAVIOR CONFIRMED`

> This document records the findings of the 13-page independent forensic report supplied for archival. It is a documentation/evidence record, not a new independent source-code audit by the repository publisher. The report's source-level findings and their limitations are distinguished below.

## 1. Executive finding

The recorded SEARCH-61 execution was **not a pure Fixed-Nodes search**. According to the supplied forensic source review, both Baseline and Candidate were run through a path in which a node limit and a finite time limit were simultaneously active:

- Fastchess configuration supplied `nodes=100000` per engine.
- The same configuration also supplied a `10+1` clock: 10,000 ms base time and 1,000 ms increment.
- The pinned Fastchess source constructs a UCI `go` command containing the node limit and clock fields.
- The reviewed PyChess UCI path parses the node limit and computes a finite internal time limit from the clock fields.
- The reviewed Searcher checks both termination conditions during search: node cutoff at the node threshold and time cutoff periodically (reported as every 1,024 nodes).

The report therefore selects **`MIXED RESOURCE BEHAVIOR CONFIRMED` at the search-mechanism level**. This means that both cutoff conditions were active in the reviewed execution path. It does **not** establish which condition ended any particular historical search, nor the proportion of moves ended by either condition.

## 2. Evidence identity and integrity

| Item | Reported value |
|---|---|
| GitHub Actions Artifact ID | `17904798967` |
| Workflow Run ID | `51927029457` |
| Retrieved ZIP size | `919,729 bytes` |
| ZIP SHA-256 | `34603bd7d809983125392594b5ed349b825c8fe96a077cd60b4898971e575fda` |
| Manifest payload entries | `81` |
| ZIP entries including manifest | `82` |
| Manifest verification | `81/81` payload files matched; zero missing, unexpected, or mismatched entries |

The report states that the retrieved archive's actual SHA-256 matched the recorded internal archive identity and that every payload entry matched `artifact-manifest.json`.

**Parent-bundle limitation:** the separately stated parent-bundle SHA-256,
`c243ef31e5ef8ebae720c99d68bb1896e0180f91a01a7603859bc86044fc50bd`,
was not independently verified against a separately available parent archive. The report explicitly does not claim that verification.

## 3. Pinned versions and execution configuration

The report identifies the Fastchess build as:

- Version: `alpha 1.8.3`
- Build: `d7b47e8`
- Pinned source commit: `d7b47e8dec6b564aaf4cbb2922ab37e6c6761e75`
- Recorded Fastchess binary SHA-256: `091bf93dcf08e15d14b77bc2374d0a423982b32200e8add69f17bace3a34b31f`

Across all six batch input and output configurations, the report found the same declared settings for Baseline and Candidate:

| Setting | Baseline | Candidate |
|---|---:|---:|
| `limit.nodes` | 100,000 | 100,000 |
| `limit.tc.fixed_time` | 0 | 0 |
| `limit.tc.time` | 10,000 ms | 10,000 ms |
| `limit.tc.increment` | 1,000 ms | 1,000 ms |
| `limit.tc.moves` | 0 | 0 |
| Threads | 1 | 1 |
| Hash | 32 MB | 32 MB |
| OwnBook | false | false |

The report states that the input and output configurations matched. This establishes equality of the declared configuration fields; it does not independently prove every aspect of effective runtime resource allocation (for example, the final in-process Hash allocation).

## 4. Source-level execution path described by the report

The forensic report attributes the following behavior to the pinned source revisions:

1. **Fastchess configuration and command construction:** `nodes=100000` is included in the UCI `go` command; when the clock is active, the relevant `wtime/btime/winc/binc` fields are also included.
2. **PyChess UCI parsing:** `parse_go` retains the node limit as `node_limit` and derives a finite time allowance from the clock fields.
3. **Searcher termination checks:** the search loop checks the node cutoff and the time cutoff. The report says the node condition is checked each node and the time condition every 1,024 nodes.
4. **Termination semantics:** the first condition reached ends the search.

The report references these source locations and identities:

- Fastchess commit: `d7b47e8dec6b564aaf4cbb2922ab37e6c6761e75`
  - `engine_config.hpp` — limit structure containing `tc` and `nodes`
  - `uci_engine.cpp` — combined UCI `go` construction and input handling
  - `timecontrol.cpp` — clock and increment behavior
  - `match.cpp` — waiting for `bestmove`, timeout/stop path, and sampled event handling
- PyChess source identities recorded by the report:
  - Baseline `search.py` blob: `66a9cda…`
  - Candidate `search.py` blob: `1bee9a…`
  - Shared UCI overlay blob: `3ec637d3368a614fe14ea1fb29b7cee734568286c84ce6fe848f6687ff378bf9`
  - The report identifies `parse_go`, `handle_go`, and `Searcher._tick` as the relevant path.

These are the supplied expert report's source-review findings. This archival commit does not independently re-open or re-run those historical source revisions.

## 5. Historical run accounting

The report re-counted the archived events and PGN data:

- 65 games started.
- 64 games finished.
- 1 game aborted (`Game interrupted`).
- 6,573 move events.
- 6,573 PGN plies, matching the move-event count.
- The interrupted first leg was followed by its opposite leg in the repair batch; the report says the interrupted leg itself was not replayed.
- All 64 completed games had normal termination; no completed game was recorded as a time-forfeit.
- The run represented 32 completed pairs out of a 640-pair target (5%).
- `full_strength_tournament_started=false` was recorded in `multi-batch-run-report.json`.

Accordingly, this archive is a partial integration/continuity execution, **not a completed strength tournament** and not Elo evidence.

## 6. What the archive cannot establish

The batch configurations used `engine_coms=false`. The archive therefore does not contain the raw UCI exchange needed to attribute the first stopping condition to an individual historical search.

In particular:

- There is no historical raw transcript for each `go`, `stop`, `info nodes`, and `bestmove` exchange.
- The sampled move-event node value is not necessarily the final Searcher node count. The report explains that Fastchess records the last `info` line carrying a `score`; a later final node report may not carry a score and therefore may not be represented in that event field.
- The absence of an event value equal to 100,000 does not prove that the node limit was never reached.
- Normal game termination and the absence of time forfeits do not prove that internal search time limits were inactive.
- The report cannot identify, move by move, whether the node cutoff or time cutoff occurred first.

The conclusion must therefore remain bounded: **mixed cutoff conditions were active in the reviewed search mechanism; the actual first cutoff for each archived move is unknown.**

## 7. Final hypothesis assessment

| Hypothesis | Assessment | Reason |
|---|---|---|
| Pure Fixed Nodes only | Rejected by the report | The reviewed path also establishes a finite time limit. |
| Pure time-limited only | Rejected by the report | The reviewed path also passes and checks a node limit. |
| Mixed resource behavior | Confirmed at mechanism level | Both cutoff conditions are active in the same search path. |
| Exact stopping cause for each historical move | Inconclusive | Raw UCI transcript and final per-search termination record are absent. |

## 8. Evidence required for future authorized measurement

The report recommends that any future, separately authorized measurement preserve:

1. Raw UCI communications per engine, associated with game ID and ply, including the actual `go`, relevant `info nodes`, `stop`, and `bestmove` lines.
2. A deterministic final-search record containing final `Searcher.nodes`, elapsed time, configured `node_limit`, computed `time_limit`, and an explicit termination reason such as `node_limit`, `time_limit`, `external_stop`, or `abort`.
3. Actual clock values sent with each `go` command and the corresponding internal PyChess time budget.
4. Actual Hash allocation and confirmation of accepted `setoption` values.

These are evidence requirements for a future authorized run, not authorization to run one now.

## 9. Operational disposition

**HOLD — NO NEW STRENGTH TEST — NO MERGE.**

This report:

- Does not establish an Elo improvement or regression.
- Does not authorize SPRT or a new strength tournament.
- Does not authorize replaying any historical pair.
- Does not authorize changing engine code, benchmark code, or workflow behavior.
- Does not change the status of PR #74.

PR #74 must remain **OPEN / DRAFT / UNMERGED**. The `main` branch must remain unchanged. PRs #72 and #73 remain outside this report's scope.

---

**Provenance note:** This repository document is an archival Markdown rendering of the findings in the supplied 13-page Word report, `تقرير_جنائي_حدود_موارد_SEARCH-61.docx`. It preserves the report's central verdict and material qualifications. It is not a byte-for-byte copy of the DOCX or a replacement for the original archived evidence ZIP.
