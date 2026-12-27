#!/usr/bin/env python3
"""Real-evidence crash-window probes for the SEARCH-61 cross-run resume test."""
from __future__ import annotations

import argparse
import copy
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.benchmark_engine_ab_resume import (
    ZERO_HASH,
    ResumeError,
    append_event,
    atomic_write_json,
    create_batch_manifest,
    file_sha256,
    hash_manifest,
    load_state,
    new_state,
    record_pair_attempt,
    reconcile_event_chain,
    register_batch,
    sha256_bytes,
    verify_batch_manifest,
    verify_event_chain,
)
from tools.search61_resume_runner import (
    ARTIFACT_MANIFEST,
    _base_config,
    _command,
    _json_write,
    _read_event_lines,
    _version,
    negative_artifact_checks,
    verify_artifact_manifest,
    write_artifact_manifest,
)
from tools import benchmark_engine_ab as bench
from tools.search61_fastchess_gate import launch_fastchess
from tools.search61_position_identity import canonical_epd_identity


def _validate_crash_probe_opening(start_fen: str, source_epd: str) -> None:
    """Reject a crash-probe game that does not replay the exact legal source position."""
    try:
        observed = canonical_epd_identity(start_fen)
        expected = canonical_epd_identity(source_epd)
    except ValueError as exc:
        raise ResumeError(f"Crash-probe opening contains an invalid FEN/EPD: {exc}") from exc
    if observed != expected:
        raise ResumeError("Crash-probe game start FEN differs from its pinned source EPD")


def _expect_reject(label: str, operation) -> dict[str, Any]:
    try:
        operation()
    except (ResumeError, OSError, ValueError) as exc:
        return {"case": label, "outcome": "safe_rejection", "reason": str(exc)}
    raise ResumeError(f"{label}: tampered/incomplete data was accepted")


def _copy_tree(source: Path, target: Path) -> Path:
    if target.exists():
        raise FileExistsError(target)
    shutil.copytree(source, target)
    return target


def _real_interrupt_during_second_leg(
    *,
    binary: Path,
    identity: dict[str, Any],
    opening_file: Path,
    baseline_dir: Path,
    candidate_dir: Path,
    output_dir: Path,
    run_id: str,
) -> dict[str, Any]:
    """Start an actual Candidate-Black game and SIGTERM while a score-bearing search is active."""
    output_dir.mkdir(parents=True, exist_ok=False)
    config = _base_config(
        state=new_state(identity),
        baseline_dir=baseline_dir,
        candidate_dir=candidate_dir,
        opening_file=opening_file,
        output_dir=output_dir,
        mode="fixed_nodes",
        rounds=1,
        games=1,
        reverse=True,
        sprt_enabled=False,
        random_openings=False,
    )
    config_path = output_dir / "config.input.json"
    events_path = output_dir / "events.ndjson"
    stdout_path = output_dir / "stdout.txt"
    stderr_path = output_dir / "stderr.txt"
    _json_write(config_path, config)
    command = _command(binary, config_path, events_path)
    _json_write(output_dir / "command.json", {"argv": command, "cwd": str(ROOT)})

    triggered = False
    killed = False
    started_at = time.monotonic()
    with stdout_path.open("x", encoding="utf-8") as stdout, stderr_path.open(
        "x", encoding="utf-8"
    ) as stderr:
        with launch_fastchess(
            command, cwd=ROOT, output_dir=output_dir,
            operation_id=f"search61-crash-probe:{identity['experiment_id']}:case-03-interrupted-second",
            stdout=stdout, stderr=stderr, text=True,
            env={**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1"},
        ) as process:
            deadline = started_at + 900
            while process.poll() is None and time.monotonic() < deadline:
                if events_path.is_file():
                    try:
                        events = _read_event_lines(events_path, allow_torn_tail=True)
                    except ResumeError:
                        events = []
                    started = [
                        e for e in events
                        if e.get("event") == "game_started" and e.get("game") == 1
                    ]
                    thinking = [
                        e for e in events
                        if e.get("event") == "thinking"
                        and e.get("game") == 1
                        and e.get("engine") in ("PyChess-candidate", "PyChess-baseline")
                    ]
                    finished = [
                        e for e in events
                        if e.get("event") == "game_finished" and e.get("game") == 1
                    ]
                    if started and thinking and not finished:
                        process.send_signal(signal.SIGTERM)
                        triggered = True
                        break
                time.sleep(0.01)
            if not triggered:
                process.send_signal(signal.SIGTERM)
                try:
                    process.wait(timeout=45)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    killed = True
                raise ResumeError(
                    "Could not observe a score-bearing Fastchess thinking event before the safety timeout"
                )
            try:
                returncode = process.wait(timeout=45)
            except subprocess.TimeoutExpired:
                process.kill()
                returncode = process.wait()
                killed = True

    events = _read_event_lines(events_path)
    started = [e for e in events if e.get("event") == "game_started" and e.get("game") == 1]
    thinking = [e for e in events if e.get("event") == "thinking" and e.get("game") == 1]
    finished = [e for e in events if e.get("event") == "game_finished" and e.get("game") == 1]
    aborted = [e for e in events if e.get("event") == "game_aborted" and e.get("game") == 1]
    tournament_finished = [
        e for e in events if e.get("event") == "tournament_finished"
    ]
    if len(started) != 1 or not thinking or finished or len(aborted) != 1:
        raise ResumeError(
            "Second-leg interrupt did not yield exactly one started, thinking, aborted, and zero finished games"
        )
    if not tournament_finished or tournament_finished[-1].get("reason") != "interrupted":
        raise ResumeError("Fastchess did not report interrupted tournament termination")
    if started[0].get("white") != "PyChess-baseline" or started[0].get("black") != "PyChess-candidate":
        raise ResumeError("Interrupted game was not the missing Candidate-Black leg")
    source_lines = [line.strip() for line in opening_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    if len(source_lines) != 1:
        raise ResumeError("Crash-probe must use exactly one pinned source opening")
    _validate_crash_probe_opening(started[0].get("start_fen", ""), source_lines[0])
    return {
        "run_id": str(run_id),
        "returncode": returncode,
        "forced_kill_used": killed,
        "started_games": len(started),
        "thinking_events": len(thinking),
        "finished_games": len(finished),
        "aborted_games": len(aborted),
        "finish_reason": tournament_finished[-1].get("reason"),
        "events_sha256": file_sha256(events_path),
        "pgn_sha256": file_sha256(output_dir / "games.pgn") if (output_dir / "games.pgn").is_file() else None,
        "config_sha256": file_sha256(config_path),
        "stdout_sha256": file_sha256(stdout_path),
        "stderr_sha256": file_sha256(stderr_path),
    }


def run_probes(
    *, binary: Path, producer_root: Path, output_root: Path, run_id: str,
) -> dict[str, Any]:
    producer_root, output_root = Path(producer_root), Path(output_root)
    if output_root.exists() and any(output_root.iterdir()):
        raise FileExistsError(f"Refusing to overwrite crash-probe output: {output_root}")
    output_root.mkdir(parents=True, exist_ok=True)

    root_manifest = verify_artifact_manifest(producer_root)
    producer_report = json.loads((producer_root / "producer-report.json").read_text(encoding="utf-8"))
    original_state = load_state(producer_root / "state.json")
    identity = original_state["identity"]
    partial_dir = producer_root / "batches" / "batch-partial-0001"
    partial_manifest = verify_batch_manifest(partial_dir, original_state["experiment_id"])
    first_leg = original_state["pairs"]["1"]["games"]["candidate_white"]
    if original_state["completed_pairs"] != 0 or first_leg["result"] not in ("W", "D", "L"):
        raise ResumeError("Producer artifact does not contain a durable uncounted first game")
    if sha256_bytes((partial_dir / "games.pgn").read_bytes()) != partial_manifest["files"]["games.pgn"]["sha256"]:
        raise ResumeError("First-leg PGN SHA differs from the registered batch Manifest")

    cases: list[dict[str, Any]] = []

    # Case 1: a completed batch/checkpoint exists, but the uploaded root Manifest is absent.
    no_upload = _copy_tree(producer_root, output_root / "case-01-before-upload")
    (no_upload / "producer-report.json").unlink()
    cases.append(_expect_reject(
        "01_batch_complete_before_artifact_upload_missing_producer_commit_record",
        lambda: verify_artifact_manifest(no_upload),
    ))

    # Case 2: the producer's real first color game survives, yet is not included in Pentanomial.
    first_leg_summary = {
        "case": "02_first_game_saved_before_second",
        "outcome": "safe_recovery",
        "first_leg_result": first_leg["result"],
        "first_leg_pgn_sha256": first_leg["evidence"]["pgn_sha256"],
        "first_leg_events_sha256": first_leg["evidence"]["events_sha256"],
        "completed_pairs": original_state["completed_pairs"],
        "pentanomial_counts": producer_report["partial_batch"]["pentanomial_counts"],
        "first_leg_preserved": True,
        "pair_not_counted": True,
    }
    if sum(first_leg_summary["pentanomial_counts"].values()) != 0:
        raise ResumeError("Incomplete first pair entered Pentanomial")
    cases.append(first_leg_summary)

    # Case 3: run the missing Candidate-Black game in real Fastchess and interrupt during search.
    opening_lines = (producer_root / "openings.epd").read_text(encoding="utf-8").splitlines()
    order = original_state["identity"]["opening_order"]
    opening_by_hash = {
        sha256_bytes(line.encode("utf-8")): line for line in opening_lines
    }
    try:
        repair_epd = opening_by_hash[order[0]]
    except KeyError as exc:
        raise ResumeError("Pinned first opening is missing from Artifact EPD file") from exc
    interrupt_opening = output_root / "case-03-interrupted-second" / "opening.epd"
    interrupt_opening.parent.mkdir(parents=True)
    interrupt_opening.write_text(repair_epd + "\n", encoding="utf-8")

    worktree_root = Path(tempfile.mkdtemp(prefix="search61-crash-probe-worktrees-"))
    worktrees: list[Path] = []
    try:
        baseline_dir = bench.add_verified_worktree(worktree_root / "baseline", identity["baseline_sha"])
        worktrees.append(baseline_dir)
        candidate_dir = bench.add_verified_worktree(worktree_root / "candidate", identity["candidate_sha"])
        worktrees.append(candidate_dir)
        overlay = bench.apply_shared_protocol_overlay(
            baseline_dir, candidate_dir, ROOT / "pychess_engine" / "uci.py",
            baseline_uci_blob_sha=identity["baseline_uci_blob_sha"],
            candidate_uci_blob_sha=identity["candidate_uci_blob_sha"],
        )
        if overlay["overlay_sha256"] != identity["shared_uci_sha256"]:
            raise ResumeError("Crash probe applied a different Shared Protocol Overlay")
        crash_evidence = _real_interrupt_during_second_leg(
            binary=binary, identity=identity, opening_file=interrupt_opening,
            baseline_dir=baseline_dir, candidate_dir=candidate_dir,
            output_dir=output_root / "case-03-interrupted-second" / "batch",
            run_id=run_id,
        )
    finally:
        bench.remove_engine_worktrees(worktrees)
        shutil.rmtree(worktree_root, ignore_errors=True)
    crash_state = new_state(identity)
    crash_batch_dir = output_root / "case-03-interrupted-second" / "batch"
    crash_manifest = create_batch_manifest(
        crash_batch_dir, crash_state["experiment_id"], "batch-crash-probe"
    )
    register_batch(crash_state, "batch-crash-probe", crash_manifest, run_id)
    record_pair_attempt(
        crash_state, 1, order[0], "candidate_black", "batch-crash-probe", "aborted",
        fastchess_game_id=1, reason="SIGTERM after a score-bearing thinking event",
    )
    atomic_write_json(crash_batch_dir.parent / "attempt-state.json", crash_state)
    if crash_evidence["finished_games"] != 0 or crash_evidence["aborted_games"] != 1:
        raise ResumeError("Interrupted second leg was counted as a completed game")
    cases.append({
        "case": "03_interrupt_during_second_game",
        "outcome": "safe_recovery",
        **crash_evidence,
        "aborted_attempt_recorded": True,
        "counted_as_finished": False,
    })

    # Case 4: PGN survives, NDJSON tail/contents do not. Manifest validation must reject it.
    pgn_only = _copy_tree(partial_dir, output_root / "case-04-pgn-before-ndjson")
    (pgn_only / "events.ndjson").write_bytes(b'{"event":"tournament_started"}\n')
    cases.append(_expect_reject(
        "04_pgn_written_before_ndjson",
        lambda: verify_batch_manifest(pgn_only, original_state["experiment_id"]),
    ))
    if not (pgn_only / "games.pgn").is_file():
        raise ResumeError("Case 4 did not preserve the real first-leg PGN")

    # Case 5: durable event journal is one batch_commit ahead of the last state checkpoint.
    stale_state = copy.deepcopy(original_state)
    stale_state["event_chain_count"] = 0
    stale_state["event_chain_tip"] = ZERO_HASH
    stale_path = output_root / "case-05-stale-snapshot.json"
    atomic_write_json(stale_path, stale_state)
    reloaded = load_state(stale_path, identity)
    journal = producer_root / "events.chain.ndjson"
    reconciled = reconcile_event_chain(journal, reloaded)
    verify_event_chain(journal, reloaded)
    cases.append({
        "case": "05_ndjson_written_before_snapshot",
        "outcome": "safe_recovery",
        "journal_records": len(reconciled),
        "snapshot_reconciled": True,
        "completed_pairs": reloaded["completed_pairs"],
    })

    # Case 6: snapshot and evidence exist but the root upload checkpoint does not.
    no_root_manifest = _copy_tree(producer_root, output_root / "case-06-snapshot-before-artifact")
    (no_root_manifest / ARTIFACT_MANIFEST).unlink()
    cases.append(_expect_reject(
        "06_snapshot_before_artifact_upload",
        lambda: verify_artifact_manifest(no_root_manifest),
    ))

    # Case 7: wrong identity, corrupted file content, or tampered checkpoint SHA is rejected.
    negative = negative_artifact_checks(producer_root)
    if not all(negative.values()):
        raise ResumeError(f"At least one negative Artifact integrity check failed: {negative}")
    cases.append({
        "case": "07_mismatched_sha_identity_or_corrupt_files",
        "outcome": "safe_rejection",
        **negative,
    })

    report = {
        "producer_run_id": producer_report["producer_run_id"],
        "consumer_probe_run_id": str(run_id),
        "producer_experiment_id": original_state["experiment_id"],
        "producer_root_manifest_sha256": sha256_bytes(
            json.dumps(root_manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ),
        "producer_batch_manifest_sha256": hash_manifest(partial_manifest),
        "cases": cases,
        "passed_cases": sum(case["outcome"] in ("safe_recovery", "safe_rejection") for case in cases),
        "total_cases": 7,
    }
    if report["passed_cases"] != 7:
        raise ResumeError("Not all seven crash-window scenarios produced a safe, explicit outcome")
    (output_root / "crash-window-report.json").write_text(
        json.dumps(report, sort_keys=True, indent=2), encoding="utf-8"
    )
    write_artifact_manifest(output_root)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fastchess", type=Path, required=True)
    parser.add_argument("--producer-artifact", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    try:
        result = run_probes(
            binary=args.fastchess.resolve(),
            producer_root=args.producer_artifact,
            output_root=args.output_root,
            run_id=args.run_id,
        )
        print(json.dumps(result, sort_keys=True, indent=2))
        return 0
    except (OSError, subprocess.CalledProcessError, ResumeError, ValueError) as exc:
        print(f"SEARCH-61 crash-window probe failed safely: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
