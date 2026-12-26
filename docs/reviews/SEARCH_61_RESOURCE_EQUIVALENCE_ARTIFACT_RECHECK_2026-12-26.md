# SEARCH-61 — Independent Recheck of Artifact 17904798967
Date: 2026-12-26

## Purpose and scope

This is a supplementary, read-only recheck of the latest inner GitHub Actions artifact, ID `17904798967`, associated with run `51927029457`. It supplements (does not replace) `SEARCH_61_RESOURCE_EQUIVALENCE_REVIEW_2026-12-26.md`.

The artifact was downloaded directly from GitHub Actions during this review. The downloaded file was:

- Name: `SEARCH61-artifact-17904798967.zip`
- Size: 919,729 bytes
- SHA-256: `34603bd7d809983125392594b5ed349b825c8fe96a077cd60b4898971e575fda`
- ZIP integrity: `unzip -t` passed; no compressed-data errors.
- Entries: 82 total (81 payload files plus `artifact-manifest.json`).

This recheck covers this 919,729-byte inner artifact only. It does not claim to have independently reprocessed the 1,980,813-byte parent bundle ZIP.

## Manifest verification

The root `artifact-manifest.json` declares 81 payload files. The ZIP contains exactly those 81 payload paths plus the manifest itself:

- Unlisted payload files: 0
- Manifest entries without a corresponding payload: 0
- Size mismatches: 0
- SHA-256 mismatches: 0

All 81 declared payload files were independently checked against their recorded byte sizes and SHA-256 digests. The manifest inventory is complete for this artifact.

## Direct confirmation of mixed resource limits

All six batch `config.input.json` files were inspected:

- `batch-0002-0002`
- `batch-0003-0012`
- `batch-0013-0022`
- `batch-0023-0032`
- `batch-partial-0001`
- `batch-repair-0001`

For both engines in every one of those six files, the recorded Fastchess engine limit contains both:

- `nodes: 100000`
- `tc.time: 10000` milliseconds
- `tc.increment: 1000` milliseconds

The batch command records invoke Fastchess with the saved config and event output, including `-strict`. The event streams also record the tournament time control as `10+1` and game-start clocks of 11,000 ms.

**Confirmed configuration fact:** the recorded experiment configuration combines a 100,000-node engine limit with a 10+1 tournament clock. However, this combination is not by itself proof of a protocol defect or time-limited search. Fastchess documentation explicitly describes a supported usage pattern that combines per-engine `nodes=N` with a shared `tc=...` setting (see the official [Fastchess manual example](https://github.com/Disservin/fastchess/blob/master/man.md#examples)). The manual page currently visible is the repository's master documentation, not yet a source-level confirmation for the exact pinned v1.8.3-alpha binary.

Therefore, the configuration alone does **not** establish that the node limit was ignored or that the time control terminated searches. The unresolved question is how the pinned Fastchess binary translates this combined configuration into UCI `go` commands, and how the PyChess engine responds when both node and clock parameters are present.

## Recomputed move-record statistics

The six batch event streams contain:

- 65 `game_started` records
- 64 `game_finished` records
- 1 `game_aborted` record
- 6,573 `move` records
- 0 move records marked `legal: false`

The single aborted game has no move records. The 64 finished games account for the recorded move events. There are 6,568 move records with all three of `nodes`, `nps`, and `depth` present: 3,295 Candidate records and 3,273 Baseline records. Five additional Baseline move records contain `time_ms` and move/result fields but omit `nodes`, `nps`, and `depth`. Thus, “6,568” is the number of complete search-metric records, not the total number of `move` events.

Recomputed values from the event `move` records:

| Metric | Candidate | Baseline |
|---|---:|---:|
| Records with nodes/NPS/depth | 3,295 | 3,273 |
| Mean nodes | 17,691.10 | 8,910.00 |
| Median nodes | 15,264 | 6,517 |
| Maximum nodes | 99,961 | 99,908 |
| Mean NPS | 27,259.95 | 13,326.22 |
| Median NPS | 25,373 | 10,607 |
| Mean depth | 9.108 | 7.990 |
| Median depth | 6 | 4 |
| Records with depth >= 128 | 67 | 63 |
| Mean move time (`time_ms`) | 801.55 ms | 808.21 ms |
| Median move time (`time_ms`) | 795 ms | 807 ms |

The Candidate/Baseline ratios are:

- Mean nodes: approximately 1.986x.
- Mean NPS: approximately 2.046x.
- Mean recorded move time: approximately 0.992x (the averages differ by less than 1%).

This additional timing observation is important, but it is not conclusive by itself. The engines consume nearly the same recorded time per move while the Candidate records almost twice as many nodes. That pattern is consistent with time-limited behavior, but it could also arise from the engine's own search/time-management behavior or from the way Fastchess records UCI search information. Without the actual UCI `go` commands and the pinned engine's handling of them, the event records do not identify the terminating limit.

## What is established, and what remains unproven

### Established from the downloaded artifact

1. Both `nodes=100000` and `tc=10+1` are present for both engines in all six batch input configs.
2. The latest artifact's root manifest is complete and all 81 payload size/hash records match.
3. The event-derived node, NPS, depth, and time statistics above reproduce from the raw `move` records.
4. The sample contains 64 finished games, one aborted attempt, and no move event marked illegal.
5. Candidate and Baseline have materially different node counts despite nearly equal mean recorded move time.

### Still requiring Fastchess/UCI source-level confirmation

The artifact's batch configs and event stream do not, by themselves, expose the exact UCI `go` command sent to each engine. In particular, the config records have `engine_coms: false`, so raw engine communication is not preserved in the Fastchess logs.

Consequently, the recheck does not claim to have proven the exact internal precedence rule Fastchess v1.8.3-alpha applies when both a node limit and a time control are configured. The near-equal move times and approximately 2x node/NPS difference make time-limited behavior the strongly supported explanation, but the precise UCI termination mechanism still needs source-level confirmation or a separately authorized protocol test.

The appropriate disposition is therefore:

- **Fixed Nodes isolation: NOT YET VERIFIED.** Both `nodes` and `tc` are configured; official Fastchess documentation shows this combination can be intentional, so this fact alone does not invalidate the node limit.
- **Time-limited behavior: plausible but NOT PROVEN.** The move-time/node pattern is a warning signal; exact UCI command semantics and engine behavior remain to be confirmed.
- **Strength/Elo conclusion: NOT ESTABLISHED.** The 32-pair result remains inconclusive and cannot be used as an uncontaminated fixed-nodes strength measurement.

## Required next step

Conduct a read-only examination of the exact Fastchess v1.8.3-alpha source corresponding to the pinned binary and determine how its engine limit `nodes` and clock `tc` are translated into UCI search commands and termination conditions. Also inspect the engine's UCI `go` parser to establish whether it honors `nodes`, clock fields, or both, and how it resolves simultaneous limits.

Do not replay any historical pair and do not launch Fastchess as part of this source review. Any future experiment must separate Fixed Nodes from Fixed Time in both configuration and recorded protocol evidence.

## Safety statement

This recheck was read-only. No repository code, workflow, historical artifact, or match record was modified. No Fastchess process, chess game, benchmark, or workflow dispatch was started. PR #72, PR #73, and `main` remain outside scope.

**Disposition remains HOLD — BLOCKERS REMAIN — NO MERGE.**
