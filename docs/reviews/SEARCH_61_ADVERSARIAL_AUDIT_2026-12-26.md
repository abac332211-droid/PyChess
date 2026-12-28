# SEARCH-61 — Independent Evidence Audit (2026-12-26)

## Executive decision

**HOLD — NO MERGE. PR #74 must remain OPEN and DRAFT.**

This report records a read-only audit of the SEARCH-61 evidence bundle, its three source workflow artifacts, the current PR head, and the relevant implementation. It does not authorize or claim a completed strength result. No benchmark, Fastchess process, game, workflow dispatch, source-code change, or main update was performed as part of this audit.

## Scope and immutable references

- Repository: abac332211-droid/PyChess
- Pull request: https://github.com/abac332211-droid/PyChess/pull/74
- Audited PR head: 9d42dad79579b9251cbcabe0a0a114d396bd2b5a
- Base/main observed: 93b708047d84b58118b005876bbdef5f407c919a
- PR state observed: OPEN / DRAFT / UNMERGED
- Evidence bundle: PyChess-SEARCH61-evidence-bundle.zip
- Evidence bundle Git blob: 348de6e3da368d7b5e54350ad676f7f878f4ba7a
- Evidence bundle size: 1,980,813 bytes
- Evidence bundle SHA-256: c243ef31e5ef8ebae720c99d68bb1896e0180f91a01a7603859bc86044fc50bd

The bundle was introduced after commit c388360310e2bee2b3ba03778e351597fe4140f5; comparison to the audited head shows two commits, adding the bundle and its evidence README. No source-code changes are present in that two-commit interval.

## Workflow artifacts and provenance

The three artifacts referenced by the evidence README were confirmed against GitHub Actions metadata:

| Artifact ID | Workflow run | Workflow result | Artifact size |
|---|---:|---|---:|
| 17901936756 | [51918991993](https://github.com/abac332211-droid/PyChess/actions/runs/51918991993) | completed / failure | 402,368 bytes |
| 17903925956 | [51923497343](https://github.com/abac332211-droid/PyChess/actions/runs/51923497343) | completed / success | 677,277 bytes |
| 17904798967 | [51927029457](https://github.com/abac332211-droid/PyChess/actions/runs/51927029457) | completed / success | 919,729 bytes |

All three artifacts were available and not expired at the time of inspection. Their workflow run IDs, artifact IDs, names, and sizes match the GitHub Actions records.

## Archive integrity and manifest audit

### Source artifact — run 51918991993

- ZIP structure passed integrity testing.
- 60 ZIP entries were present: 59 payload files plus artifact-manifest.json.
- The root artifact manifest declares 50 payload files.
- **Nine payload files are present but absent from the root manifest.**
- The unlisted files include the raw files for batches/batch-0003-0012/ (command.json, input/output configs, events, Fastchess log, PGN, stdout/stderr) and multi-batch-failure.json.
- The source artifact has no manifest.json for batch-0003-0012.
- The 50 entries actually listed in the root manifest had matching sizes and SHA-256 values.
- Four internal batch/reference manifests present in this archive had matching file sizes and SHA-256 values for the files they listed.

**Finding:** the ZIP is readable and its listed hashes validate, but the root inventory is incomplete. The source artifact must not be described as having a complete root manifest.

### Resume artifact — run 51923497343

- ZIP structure passed integrity testing.
- Root artifact manifest inventory, file sizes, and SHA-256 values matched the extracted payload.
- Batch manifests and the files they cover validated.
- state.json records 22 completed pairs.
- final-state.json is a one-pair snapshot, not a final snapshot of the 22-pair state.

### Integration artifact — run 51927029457

- ZIP structure passed integrity testing.
- Root artifact manifest inventory, file sizes, and SHA-256 values matched the extracted payload.
- Batch manifests and the files they cover validated.
- state.json records 32 completed pairs.
- final-state.json is a one-pair snapshot, not a final snapshot of the 32-pair state.

The shared batch files and raw evidence common to the resume and integration artifacts were compared; their contents and hashes matched. The source artifact's unlisted raw files for batch 0003-0012 were also checked against the corresponding later evidence where the same files were present.

## Failure and recovery analysis

The failed source run records the specific validator failure:

**Game 21 did not use pinned opening at pair 11**

The recovery implementation added a narrow EPD/FEN normalization for a non-capturable en-passant target omitted by Fastchess's FEN serializer. The code preserves the first three FEN fields, only removes an en-passant square when there is no adjacent pawn of the side to move capable of capturing, verifies the remaining opening identity, and retains the original pinned EPD opening hash in the durable ledger.

The recovery report records restoration and continuation through pairs 3–12 (10 pairs / 20 games) without replaying the prior completed pairs. The later 22-pair and 32-pair states are consistent with that continuation. This is evidence supporting the documented explanation of the failed pair; it is not proof of a completed strength experiment.

## Cross-checks of games and event evidence

For completed batches in the resume and integration artifacts, the audit cross-checked the game records in NDJSON against PGN headers and validation/leg summaries, including game identity, player colors, start FEN, result, and candidate perspective. No discrepancies were found in the inspected completed records.

The event-chain records were checked for sequence continuity, previous-hash linkage, record hashes, state checkpoint/tip consistency, and referenced batch-manifest hashes. The checks passed for the inspected resume/integration evidence and available source-artifact chains.

The current implementation's root artifact verifier in tools/search61_resume_runner.py rejects inventory mismatches, symbolic links, size mismatches, and SHA-256 mismatches. This is fail-closed behavior. It is important not to confuse this current verifier with the missing historical helper paths listed below.

## Statistical and protocol findings

The recorded identity shared by the resume and integration states includes:

- Baseline SHA: 4d6c19a78d00b71edcbed1f3898df10c04a67631
- Candidate SHA: 95bb9f9b410936c8c9e6b946f543bb3a00e92faf
- Mode: Fixed Nodes
- Opening set: 640 positions
- Opening seed: 20261225
- Nodes per move: 100,000
- Hash: 32 MB; Threads: 1; concurrency: 1
- SPRT: Logistic Pentanomial, Elo0=0, Elo1=+2, alpha=beta=0.05

The current implementation's pentanomial_llr path was independently evaluated against the State-12 reference. With the recorded 0/+2 logistic parameters, the recomputed value was:

**0.06886267105643595**

This matches the reference value in the recovery report. Therefore, the older reported LLR defect must not be carried forward as a defect in this current calculation path. The earlier helper tools/search61_state12_verify.py is absent from the current PR head.

The available snapshots are partial execution states: 2, 22, and 32 completed pairs. The 22- and 32-pair reports remain **inconclusive**. No 640-pair Fixed Nodes experiment is complete, and no completed independent Fixed Time experiment is established by these artifacts. A successful CI run or a valid partial LLR is not a strength conclusion.

## Current PR and workflow state

At the audited head:

- PR #74 is OPEN, DRAFT, and UNMERGED.
- main remains at 93b708047d84b58118b005876bbdef5f407c919a.
- The four PR workflow runs associated with the audited head reported 16/16 successful jobs: Android (1), Search Depth/Quiescence (8), SEARCH-61 resumability/UCI Strict (4), and Educational Arrows (3).
- These are validation checks, not a completed strength tournament.
- The dedicated SEARCH-61 strength workflow is manual-only (workflow_dispatch).
- The multi-batch, fixed-time producer/consumer, and cross-run producer/consumer workflows use specific trigger-file paths. This report is placed outside those trigger paths.
- The historical continuation workflow itself can execute a real Fastchess pair when its trigger file changes. This audit did not modify that trigger file or dispatch that workflow.

## Outstanding issues and limits

1. The first/source artifact has a nine-file root-manifest inventory gap and lacks the batch-0003-0012 manifest.
2. final-state.json is a stale one-pair snapshot in the resume and integration artifacts, while state.json carries the later 22/32-pair state. Its internal integrity does not make it the final execution state; this naming/consistency issue should be corrected or explicitly documented.
3. The following previously discussed hardening files are **not present** at the audited PR head (GitHub returned 404 for each):
   - tools/search61_state12_verify.py
   - tools/fastchess_guard.py
   - tools/fen_semantics.py

   Their earlier test results cannot be represented as code currently included in this PR.
4. The earlier adversarial findings about permit-ID validation, guard lock replacement/audit-write failure, general FEN legality, and complete PGN/event semantic verification are not closed merely by the evidence bundle. They require current, path-specific implementation and tests before being declared resolved.
5. No final Elo estimate, H0/H1 acceptance, or completed strength result is supported by the current partial run.

## Required disposition

**Keep PR #74 OPEN / DRAFT. Do not merge. Do not start the strength gate on the basis of these partial artifacts.**

Before reconsidering the HOLD:

1. Resolve or formally document the stale final-state.json snapshot semantics.
2. Preserve the source artifact unchanged; if a corrected inventory is needed, publish a separately named, newly generated manifest/report rather than rewriting historical evidence.
3. Decide which missing hardening components are required in scope; if required, implement and test them on the current branch with explicit review of all Fastchess launch paths.
4. Only after those gates pass, separately authorize the full strength protocol. Keep Fixed Nodes and Fixed Time results distinct.

## Audit execution statement

This audit was read-only with respect to repository contents and execution. No repository file was changed during evidence inspection; no branch was created for the audit; no commit was pushed by the audit before this report; no workflow was dispatched; no Fastchess process or chess game was run; and main was not modified.
