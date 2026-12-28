# SEARCH-61 evidence register

**Status: HOLD — evidence preservation and independent review only. No strength claim is accepted.**

This register records the evidence currently associated with PR #74. It is an index and provenance note, not a replacement for the original workflow artifacts and not an independently verified reconstruction of the 12-pair checkpoint.

## Repository and experiment identity

- Repository: `abac332211-droid/PyChess`
- PR: [#74](https://github.com/abac332211-droid/PyChess/pull/74) — OPEN / DRAFT / NOT MERGED
- Evidence-index commit parent (reviewed PR head): `c388360310e2bee2b3ba03778e351597fe4140f5`
- Base/main observed during this review: `93b708047d84b58118b005876bbdef5f407c919a`
- Baseline engine: `4d6c19a78d00b71edcbed1f3898df10c04a67631`
- Candidate engine: `95bb9f9b410936c8c9e6b946f543bb3a00e92faf`
- Shared UCI overlay SHA-256: `546a35671b81cef33eaf032497519f42af4bbf4308f6610628b176347bfa5492`
- Fastchess: `v1.8.3-alpha`

## Original workflow artifacts

The following GitHub Actions artifacts were listed as available when this register was prepared. Their retention is governed by GitHub Actions artifact-retention settings; these links are not permanent archival guarantees.

| Run | Artifact ID | Artifact name | Size (bytes) | SHA-256 of ZIP |
|---|---:|---|---:|---|
| [51918991993](https://github.com/abac332211-droid/PyChess/actions/runs/51918991993) | 17901936756 | search61-multibatch-run-51918991993 | 402,368 | `bdebd7555227c5376204df6f34bea26f940214251f3131bc6bc7a695b3dfb4aa` |
| [51923497343](https://github.com/abac332211-droid/PyChess/actions/runs/51923497343) | 17903925956 | search61-multibatch-run-51923497343 | 677,277 | `e153d06bc325d4423c1a8eb231aa2fa82b34909f9381fc91a9e8fa8856016c9a` |
| [51927029457](https://github.com/abac332211-droid/PyChess/actions/runs/51927029457) | 17904798967 | search61-multibatch-run-51927029457 | 919,729 | `34603bd7d809983125392594b5ed349b825c8fe96a077cd60b4898971e575fda` |

The SHA-256 values above are transcribed from the recorded archive-verification report. They have not been recomputed by this documentation-only commit.

## What the run artifacts represent

- Run `51918991993`: source evidence for pairs 3–12 (20 games, IDs 5–24). Its ZIP integrity was reported verified, but its internal manifest lists 50 files while 59 files were present (excluding the manifest); nine files were not inventoried. Do not treat its manifest as a complete inventory.
- Run `51923497343`: restored the earlier evidence and continued through pairs 13–22. Its resulting `state.json` represents 22 pairs, not 12. Its manifest was reported as 71/71 files.
- Run `51927029457`: continued through pairs 23–32. Its manifest was reported as 81/81 files.
- Across the full recorded dataset there are 32 pairs / 64 completed games, IDs 1–64, with two color legs per pair. Pairs 13–32 are real completed evidence and must remain preserved separately; they must not be folded into a 12-pair reference.

## Pair 3–12 byte-level continuity (reported verification)

- PGN SHA-256: `9939badfcb07bb2d207b59d01c67b04eee3beadb8d96f9cd517b19e204de0e33` (180,572 bytes)
- NDJSON SHA-256: `c8e93365ac4ee31d4859089b047a44774a68a046af3dca7c34fd06dc11e9fe5c` (1,396,502 bytes)
- New manifest SHA-256: `07ab5ba46570b29df5e7d77694d6a6e359fea151a5e50b73d4fe4bf0ac777405`
- Validation report SHA-256: `49d7047c1807858eba2ddd6c7b789c7aefd361cb4ef8d69e5699acc6ed6cf6ea`

These are recorded values from the prior evidence audit, not re-derived in this commit.

## State-12 checkpoint: critical qualification

There is **no standalone original GitHub Actions artifact containing the 12-pair state**.

The intermediate recovery report recorded `completed_pairs_after=12`, but the same workflow continued and the published artifact `17903925956` contains a 22-pair `state.json`. Therefore:

- Do not label artifact `17903925956` as a 12-pair checkpoint.
- A future `Reconstructed State-12 Reference` must be built only from the original evidence for pairs 1–12, with file-by-file provenance, exact hashes, a complete inventory, and explicit exclusion of pairs 13–32.
- Such a package must be labelled **reconstructed/derived**, never an original checkpoint artifact.
- It must pass an independent read-only verifier before being called an accepted reference.

## Statistical outcome — not a strength approval

At 12 pairs: W/D/L = 17/2/5 across 24 games; SPRT was inconclusive/paused.

At 32 pairs: W/D/L = 45/5/14 across 64 games; pentanomial = LL 0, LD 1, WL+DD 13, WD 4, WW 14; SPRT remained inconclusive.

No Elo or engine-strength improvement is accepted from these results. The missing LL bin is a coverage limitation in this sample, not by itself proof of a reconstruction defect. No 640-pair strength tournament is authorized by this register.

## Known integrity and process issues still open

1. `final-state.json` is a stale historical snapshot (reported SHA-256 `a5edb14253aadd47760305add9896e053fa4cedffd7965bf75321bc2e4f813e2`); the operational state is `state.json` together with the event chain and manifests. Do not use `final-state.json` as the current resumable state.
2. En-passant canonicalization must use legal en-passant semantics (for example, `python-chess` `Board.has_legal_en_passant()`), not merely the presence of an adjacent pawn.
3. FEN comparisons must not silently truncate to the first four fields. Piece placement, side to move, castling, en-passant semantics, halfmove clock, and fullmove number need an explicit, tested policy; invalid or unknown extra fields must fail closed.
4. A repository-wide one-shot execution gate is still needed at every Fastchess process-creation point. Workflow-level concurrency groups alone do not prevent cross-workflow races.
5. An independent read-only verifier for the reconstructed 12-pair package is not yet present in the reviewed tree.
6. Pair 13 has already been completed in this experiment. Do not rerun pair 13 or any other pair 1–32 in this experiment.

## Preservation and review policy

- Preserve the original workflow artifacts and their run IDs; do not rewrite or relabel their contents.
- This index is committed to the PR branch only. It does not change `main`.
- No engine code, experiment trigger, workflow, or test execution is changed by this index.
- No Fastchess run, pair replay, full strength tournament, PR merge, or PR closure is authorized.
- PR #74 remains **OPEN / DRAFT / HOLD** until the outstanding integrity gates are resolved and independently reviewed.

## Next acceptance gates

1. Download and preserve the three original ZIP artifacts outside the Actions retention window, retaining original filenames, run IDs, sizes, and SHA-256.
2. Build the derived 12-pair reference from verified source files only; publish provenance and a complete manifest.
3. Implement and test the strict FEN/legal-EP policy in a separate reviewed patch.
4. Design and test an atomic one-shot Fastchess launch gate covering every process-creation path and all relevant workflows.
5. Add a read-only verifier that rejects any state other than exactly 12 complete pairs / 24 games and detects missing, duplicate, or out-of-scope files.
6. Re-review all evidence and tests. Until then, status remains HOLD.
