# SEARCH-61 execution governance, position identity, and evidence limits

**Scope:** PR #74 engineering safeguards only. This document does not authorize Fastchess, A/B games, SPRT/Elo measurement, strength runs, or merge.

## 1. One-shot Fastchess launch policy

Every known SEARCH-61 launch entry point delegates process creation to `tools/search61_fastchess_gate.py`. The gate is fail-closed:

- It validates a private lock directory and a regular, owned lock file; symbolic links and ambiguous lock state are rejected.
- It acquires a non-blocking POSIX `flock` before creating a durable one-shot claim and before spawning the process.
- The lock descriptor is inherited by the Fastchess child. If the Python orchestrator exits unexpectedly, the child retains the lock until it exits.
- A claim is unique to the GitHub run and operation output directory. Failed or completed operations keep their claim; a duplicate invocation is rejected.
- GitHub Actions rerun attempts (`GITHUB_RUN_ATTEMPT` other than `1`) are rejected. A reviewed new run must use a new run ID.
- Process creation remains centralized. No other SEARCH-61 launcher may call `subprocess.Popen` directly.

The file lock is runner-local. The eight SEARCH-61-related workflows therefore also share the same repository-level GitHub Actions concurrency group, with cancellation disabled and `queue: max`. This prevents those workflows from running concurrently across different runners and permits up to 100 pending runs in the group. GitHub documents that excess pending runs beyond that bound may be cancelled, and queue order is based on when a run began waiting rather than guaranteed dispatch-time order. This is not a durable work queue. The file lock and Actions concurrency group provide complementary controls, not interchangeable guarantees.

## 2. Position identity contract

The repository now distinguishes three representations:

1. **Source EPD identity:** the exact four source fields, retained for opening provenance and source hashes.
2. **Canonical EPD identity:** board, side to move, castling rights, and an en-passant square only when a legal en-passant capture exists. This is used to compare the position Fastchess actually starts from.
3. **Canonical full FEN state:** all six FEN fields. Halfmove and fullmove counters are retained and compared; a full-state comparison must not silently reduce to four fields.

The legal-en-passant rule excludes a pseudo-legal capture that would expose the capturing side's king. A non-capturable EP target may be omitted when comparing semantic opening identity, but the original source EPD line and its SHA remain unchanged in the evidence ledger.

## 3. State-12 independent verifier

`tools/verify_search61_state12.py` is an offline verifier independent of the resume/recovery implementation. It checks the root inventory, file sizes and SHA-256 values, per-batch manifests, state checksum, immutable opening suite and shuffle order, provenance references, the 12-pair/24-game ledger, candidate colors and results, PGN/NDJSON consistency, event-chain integrity, and input/output resource configuration.

Usage:

    python -m tools.verify_search61_state12 --root /path/to/extracted-artifact --classification derived

Use `--classification original` only for a genuinely original run output. A locally reconstructed checkpoint must be labelled `derived` or `recovered`; it is not made original by successful replay or reconstruction.

This verifier is offline. It can validate that GitHub run and artifact IDs are numeric and consistent with the supplied provenance record, but it does not query GitHub to prove that every remote artifact still exists. That remote resolution is reported as `NOT TESTED`, which prevents an overall `PASS`.

## 4. UCI telemetry limits

SEARCH-61 capture is configured to retain Fastchess engine communications, nodes, NPS, PV, time, latency reporting, and hashfull when the engine supplies it. Current PyChess UCI `info` output includes nodes, NPS, time, and PV but does not emit a `hashfull` field. Enabling Fastchess hashfull capture therefore does **not** prove that PyChess hash occupancy was measured. Reports must state hashfull as unavailable unless a raw UCI `info ... hashfull ...` record is present.

Workflow completion, Fastchess process exit, engine search termination, resource-bound termination, and abnormal interruption are separate events. A claim about an engine's reason for stopping requires a corresponding UCI transcript or equivalent direct evidence.

## 5. Historical evidence is immutable

The pre-existing SEARCH-61 archives and manifests are not rewritten by this repair. Historical batches whose configuration included both `nodes=100000` and `tc=10+1` remain mixed-resource evidence and cannot be relabelled as a pure Fixed Nodes trial. Reconstructed State-12 data remains derived. New validation output is a separate artifact with its own manifest and hashes.

## 6. Validation boundary

The added tests use synthetic state files and short-lived local helper processes only. The CI workflow's Fastchess smoke job remains gated by `workflow_dispatch`; the ordinary push/PR validation path does not launch Fastchess. No strength result, Elo estimate, or competitive measurement is produced by these safeguards.