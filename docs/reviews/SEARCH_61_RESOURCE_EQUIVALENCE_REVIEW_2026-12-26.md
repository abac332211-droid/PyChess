# SEARCH-61 — Resource-Equivalence Review and Measurement Diagnosis
Date: 2026-12-26

## Disposition

**HOLD — BLOCKERS REMAIN — NO MERGE.**

PR #74 must remain OPEN and DRAFT. This document is a supplementary review note. It does not amend the historical evidence bundle, change engine code, alter the benchmark protocol, authorize a benchmark, or establish an Elo result.

## Provenance and verification boundary

This note records the findings supplied in the consolidated adversarial report concerning `PyChess-SEARCH61-evidence-bundle.zip` and its latest source artifact, run `51927029457` / artifact `17904798967`.

The supplied report identifies the parent bundle as 1,980,813 bytes with SHA-256:

`c243ef31e5ef8ebae720c99d68bb1896e0180f91a01a7603859bc86044fc50bd`

It reports that the latest inner artifact contains 82 files and that the event records cover 64 games and 6,568 recorded plies/move records. The detailed numerical findings below are therefore recorded as **reported observations from that review**, not as a fresh byte-for-byte reproduction performed by this commit. This distinction is deliberate: a report must not imply independent re-verification where the underlying ZIP bytes and repository source were not reprocessed in the present publication step.

The supplied inventory also states that 16 reference/support files were checked only for size and hashes rather than semantically line-by-line. Accordingly, “all bytes inspected” must not be read as “all file contents semantically audited.”

## Principal reported finding: resource equivalence is unresolved

The run identity labels the experiment `fixed_nodes` with a nominal limit of 100,000 nodes per move. The supplied review reports that Fastchess input configuration also contains a `10+1` time control.

Its aggregation of final per-move search records is:

| Reported metric | Candidate | Baseline |
|---|---:|---:|
| Mean recorded nodes per move | 17,691.1 | 8,910.0 |
| Median recorded nodes per move | 15,264 | 6,517 |
| Mean recorded NPS | 27,260 | 13,326 |
| Median recorded NPS | 25,373 | 10,607 |
| Mean final recorded depth | 9.11 | 7.99 |
| Records with depth >= 128 | 67 | 63 |

The report states that neither engine exceeded 100,000 recorded nodes in the examined records.

These figures are a **material diagnostic signal**: the recorded node consumption differs substantially between the engines, while the candidate's recorded NPS is about 2.05 times the baseline's. However, the presence of both a node limit and a time control in Fastchess configuration is not by itself evidence that the node limit was ignored. The official Fastchess manual documents a usage pattern combining per-engine `nodes=N` with a shared `tc=...` setting (see [Fastchess manual](https://github.com/Disservin/fastchess/blob/master/man.md#examples)). The exact behavior of the pinned v1.8.3-alpha binary and PyChess UCI handling still need source-level confirmation. The observed match score (45 wins, 5 draws, 14 losses from the candidate perspective; 74.2% score) therefore cannot yet be attributed solely to better search/evaluation quality, but the reason for the node-count difference remains unresolved.

### Important qualification

The simultaneous presence of `nodes: 100000` and `tc: 10+1` in a configuration does not, by itself, prove which limit actually terminated each UCI search. The recorded node counts being below 100,000 are evidence that requires explanation, but are not alone a definitive proof that the time control superseded the node limit.

Before classifying the historical run conclusively as time-limited rather than node-limited, an independent reviewer must inspect:

1. The exact Fastchess command/configuration passed to the process, including the precise scope of `nodes` and `tc`.
2. The pinned Fastchess version's implementation/semantics for simultaneous node and time limits.
3. The raw UCI `go` commands and engine `info nodes` / `bestmove` records, where captured.
4. Whether each reported event's node/NPS/depth values represent the final search iteration, cumulative search totals, or another sampling point.
5. Per-game/per-move time consumption and termination evidence, including watchdog/timeout behavior.

Until those checks agree, the strongest defensible conclusion is: **equal-node execution has not been demonstrated by the supplied records; the validity of the fixed-nodes interpretation is unresolved.**

## Statistical status

The supplied review reports 32 completed pairs (64 games), with:

- Candidate result: 45 wins, 5 draws, 14 losses.
- Pentanomial bins: LL=0, LD=0, WL+DD=5, WD=2, WW=5.
- LLR: `0.1836218495438807`.
- SPRT boundaries: approximately `[-2.9444, +2.9444]`.
- `all_five_pentanomial_bins_observed: false`.

On those reported values, the experiment is **inconclusive**. It does not accept H0 or H1 and does not establish a final Elo conclusion. The match score is descriptive only and must not be promoted to a strength claim, especially while resource equivalence remains unresolved.

The reported LLR differs from the State-12 value previously documented in the earlier audit. These refer to different partial states and must not be compared as though they were the same checkpoint. Any future validator must identify the exact pair count, source records, five-bin counts, Elo hypotheses, and Fastchess-compatible formula for every reproduced LLR.

## Other reported evidence-integrity findings

1. The first source artifact `17901936756` reportedly contains nine payload files absent from its root `artifact-manifest.json`; the later artifacts `17903925956` and `17904798967` reportedly have no root inventory gaps.
2. `final-state.json` reportedly remains at `completed_pairs: 1` in all three archives, while later operational state is represented in `state.json`. It must not be treated as the final 22- or 32-pair state.
3. The pair-1 partial and repair evidence is split across `batch-partial-0001` and `batch-repair-0001`. The pair must be interpreted from its complete ledger and both color legs, not by counting batches as pairs.
4. The reported 64-game sample contains no observed illegal move, crash, or time-loss termination. This supports operational stability only for these recorded games; it does not prove general correctness of move generation, search, or UCI handling.
5. Depth values at or above 128 are an investigation lead, not a confirmed defect. Mate handling, reporting conventions, and configured depth bounds must be checked in source before drawing a conclusion.

Historical files and artifacts must remain immutable. Any corrected manifest, reconstructed state, or new analysis must be published as a separately named derivative with explicit provenance; never rewrite the original evidence.

## Required next actions — in order

### Gate 1 — settle what actually limited the historical searches

Perform a read-only, source-backed reconstruction of the Fastchess command and UCI protocol for the exact historical run. Produce a per-move sample that links each event to its game, engine identity, elapsed time, node count, NPS, depth, and corresponding UCI command/response where available. State explicitly whether the available data can distinguish node termination from time termination. If not, classify the historical resource mode as **unverified**, not fixed-nodes proven.

### Gate 2 — repair the evidence validator, not the historical evidence

Independently validate the State-12/State-32 reconstruction and Fastchess-compatible pentanomial LLR. The validator must fail closed on missing manifest entries, inconsistent event/PGN identities, incomplete pairs, duplicate or ambiguous attempts, and mismatched experiment identity. It must not modify source artifacts.

### Gate 3 — inspect the current repository implementation and CI safety

Review the actual current PR head, all Fastchess process-launch paths, and every relevant workflow trigger before proposing any code change. A documentation-only change must not be represented as having closed code-level guard or FEN correctness findings.

### Gate 4 — return to engine-strength work only after the measurement gate

Review the actual engine source for bounded, independently testable performance/search improvements. Keep Fixed Nodes and Fixed Time as separate experiments. Do not infer Elo from NPS, depth, functional tests, or a resource-confounded match sample.

## Safety and scope statement for this publication

This commit adds documentation only. It does not change engine source, benchmark scripts, workflow YAML, trigger files, pinned SHAs, openings, seeds, node/time settings, SPRT parameters, or historical evidence. No Fastchess process, chess game, benchmark, or workflow dispatch was initiated by this publication. No historical pair was replayed. PR #72, PR #73, and `main` are outside scope and must remain untouched.

**Final decision: HOLD — BLOCKERS REMAIN — NO MERGE.**
