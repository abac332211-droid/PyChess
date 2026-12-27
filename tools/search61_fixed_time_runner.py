#!/usr/bin/env python3
"""SEARCH-61 Fixed Time 10+1 independent-workflow interruption and restoration."""
from __future__ import annotations

import argparse
import copy
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import benchmark_engine_ab as bench
from tools import search61_resume_runner as resume
from tools.benchmark_engine_ab_resume import (
    BASELINE_SHA,
    CANDIDATE_SHA,
    OPENING_SEED,
    PROTOCOL,
    ResumeError,
    aggregate_pairs,
    build_experiment_identity,
    fastchess_opening_order,
    file_sha256,
    load_state,
    new_state,
    sha256_bytes,
    verify_event_chain,
)

MODE = "fixed_time"
EXPECTED_OVERLAY_SHA256 = "546a35671b81cef33eaf032497519f42af4bbf4308f6610628b176347bfa5492"
EXPECTED_OVERLAY_BLOB = "4541ca4422ec7f09e0967db31a94e02252228641"
PROTECTED_HARNESS_PATHS = (
    "tools/benchmark_engine_ab.py",
    "tools/benchmark_engine_ab_resume.py",
    "tools/search61_resume_runner.py",
    "tools/search61_fixed_time_runner.py",
    "pychess_engine/uci.py",
)


def _json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ResumeError(f"Expected JSON object: {path}")
    return value


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout.strip()


def _prepare_identity(binary: Path, root: Path, harness_sha: str) -> tuple[dict[str, Any], list[str]]:
    opening_lines, _metadata = bench.build_opening_epd(OPENING_SEED)
    opening_file = root / "openings.epd"
    opening_file.write_text("\n".join(opening_lines) + "\n", encoding="utf-8")
    identity = build_experiment_identity(
        harness_sha=harness_sha,
        shared_uci_bytes=(ROOT / "pychess_engine" / "uci.py").read_bytes(),
        fastchess_version=resume._version(binary),
        fastchess_binary=binary,
        opening_epd_lines=opening_lines,
        mode=MODE,
    )
    if (
        identity["baseline_sha"] != BASELINE_SHA
        or identity["candidate_sha"] != CANDIDATE_SHA
        or identity["mode"] != MODE
        or identity["shared_uci_sha256"] != EXPECTED_OVERLAY_SHA256
        or identity["protocol"] != PROTOCOL
        or identity["protocol"]["fixed_time_control"] != "10+1"
        or identity["protocol"]["threads"] != 1
        or identity["protocol"]["hash_mb"] != 32
    ):
        raise ResumeError("Fixed Time experiment identity differs from pinned SEARCH-61")
    return identity, opening_lines


def _make_fixed_time_batch(
    *,
    binary: Path,
    state: dict[str, Any],
    batch_dir: Path,
    baseline_dir: Path,
    candidate_dir: Path,
    opening_file: Path,
    rounds: int,
    games: int,
    reverse: bool = False,
    sprt_enabled: bool = True,
    random_openings: bool = True,
    stop_after_finished: int | None = None,
    pair_override: int | None = None,
    expected_candidate_color: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    config = resume._base_config(
        state=state,
        baseline_dir=baseline_dir,
        candidate_dir=candidate_dir,
        opening_file=opening_file,
        output_dir=batch_dir,
        mode=MODE,
        rounds=rounds,
        games=games,
        reverse=reverse,
        sprt_enabled=sprt_enabled,
        random_openings=random_openings,
    )
    for engine in config["engines"]:
        limit = engine["limit"]
        if (
            limit["nodes"] != 0
            or limit["tc"]["time"] != 10000
            or limit["tc"]["increment"] != 1000
            or engine["options"] != [["Hash", "32"], ["OwnBook", "false"], ["Threads", "1"]]
        ):
            raise ResumeError("Fixed Time engine resources or UCI options changed")
    operation_id = f"search61-fixed-time:{state['experiment_id']}:{batch_dir.name}"
    process = resume.run_fastchess(
        binary, config, batch_dir, operation_id=operation_id,
        stop_after_finished=stop_after_finished,
        timeout_seconds=1800,
    )
    parsed = _parse_fixed_time_batch(
        batch_dir, state, opening_file,
        pair_override=pair_override,
        expected_candidate_color=expected_candidate_color,
    )
    return process, parsed


def _parse_fixed_time_batch(
    batch_dir: Path,
    state: dict[str, Any],
    opening_file: Path,
    *,
    pair_override: int | None = None,
    expected_candidate_color: str | None = None,
) -> dict[str, Any]:
    """Run the shared canonical FEN/EPD parser on a Fixed-Time batch."""
    return resume.parse_fastchess_batch(
        batch_dir, state["identity"],
        pair_override=pair_override,
        expected_candidate_color=expected_candidate_color,
        opening_epd_lines=Path(opening_file).read_text(encoding="utf-8").splitlines(),
    )


def _open_worktrees(identity: dict[str, Any], worktree_root: Path) -> tuple[Path, Path, dict[str, Any], list[Path]]:
    worktrees: list[Path] = []
    baseline_dir = bench.add_verified_worktree(worktree_root / "baseline", BASELINE_SHA)
    worktrees.append(baseline_dir)
    candidate_dir = bench.add_verified_worktree(worktree_root / "candidate", CANDIDATE_SHA)
    worktrees.append(candidate_dir)
    overlay = bench.apply_shared_protocol_overlay(
        baseline_dir, candidate_dir, ROOT / "pychess_engine" / "uci.py",
        baseline_uci_blob_sha=identity["baseline_uci_blob_sha"],
        candidate_uci_blob_sha=identity["candidate_uci_blob_sha"],
    )
    if (
        overlay["overlay_sha256"] != EXPECTED_OVERLAY_SHA256
        or overlay["overlay_blob_sha"] != EXPECTED_OVERLAY_BLOB
        or not overlay["applied_to_both"]
        or not overlay["original_blobs_identical"]
    ):
        raise ResumeError("Shared protocol overlay is not the already-pinned identical overlay")
    return baseline_dir, candidate_dir, overlay, worktrees


def _check_no_scoreless_moves(batch_dir: Path) -> dict[str, Any]:
    log = (batch_dir / "fastchess.log").read_text(encoding="utf-8", errors="replace")
    stdout = (batch_dir / "stdout.txt").read_text(encoding="utf-8", errors="replace")
    stderr = (batch_dir / "stderr.txt").read_text(encoding="utf-8", errors="replace")
    if "No info line available to extract score" in log:
        raise ResumeError(f"Fastchess still cannot extract a UCI score in {batch_dir.name}")
    if "Traceback" in stdout or "Traceback" in stderr:
        raise ResumeError(f"Python engine traceback in Fixed Time batch {batch_dir.name}")
    events = resume._read_event_lines(batch_dir / "events.ndjson")
    moves = [event for event in events if event["event"] == "move"]
    scoreless = [event for event in moves if not isinstance(event.get("score"), dict)]
    if scoreless:
        first = scoreless[0]
        raise ResumeError(
            f"Fastchess accepted a scoreless move in {batch_dir.name}: "
            f"game={first.get('game')} ply={first.get('ply')} engine={first.get('engine')}"
        )
    finished_ids = {
        event["game"] for event in events if event["event"] == "game_finished"
    }
    starts = {event["game"] for event in events if event["event"] == "game_started"}
    pgn_games, pgn_errors = bench._parse_uci_pgn_file(batch_dir / "games.pgn")
    if pgn_errors or set(pgn_games) != finished_ids or not finished_ids.issubset(starts):
        raise ResumeError(f"PGN/NDJSON/Fastchess count mismatch in {batch_dir.name}: {pgn_errors}")
    return {
        "move_events": len(moves),
        "scoreless_move_events": 0,
        "pgn_games": len(pgn_games),
        "game_started_events": len(starts),
        "game_finished_events": len(finished_ids),
        "game_aborted_events": sum(event["event"] == "game_aborted" for event in events),
        "fastchess_warning_count": sum("WARN" in line for line in log.splitlines()),
        "stderr_bytes": len(stderr.encode("utf-8")),
        "fastchess_log_sha256": file_sha256(batch_dir / "fastchess.log"),
        "stdout_sha256": file_sha256(batch_dir / "stdout.txt"),
        "stderr_sha256": file_sha256(batch_dir / "stderr.txt"),
        "pgn_sha256": file_sha256(batch_dir / "games.pgn"),
        "events_sha256": file_sha256(batch_dir / "events.ndjson"),
    }


def produce(*, binary: Path, root: Path, harness_sha: str, run_id: str) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        raise FileExistsError(f"Refusing to overwrite Fixed Time producer root: {root}")
    identity, opening_lines = _prepare_identity(binary, root, harness_sha)
    state = new_state(identity)
    chain = root / "events.chain.ndjson"
    chain.write_bytes(b"")
    state_path = root / "state.json"
    worktree_root = Path(tempfile.mkdtemp(prefix="search61-fixed-time-worktrees-"))
    worktrees: list[Path] = []
    try:
        baseline_dir, candidate_dir, overlay, worktrees = _open_worktrees(identity, worktree_root)
        batch_id = "batch-fixed-time-partial-0001"
        batch_dir = root / "batches" / batch_id
        process, parsed = _make_fixed_time_batch(
            binary=binary, state=state, batch_dir=batch_dir,
            baseline_dir=baseline_dir, candidate_dir=candidate_dir,
            opening_file=root / "openings.epd", rounds=1, games=2,
            stop_after_finished=1,
        )
        if not process["interrupted_intentionally"] or parsed["finished_games"] != 1:
            raise ResumeError("Fixed Time producer did not interrupt after exactly one finished leg")
        if len(parsed["legs"]) != 1 or parsed["legs"][0]["candidate_color"] != "candidate_white":
            raise ResumeError("Fixed Time producer did not preserve the Candidate-White first leg")
        if parsed["aborted_games"] > 1 or len(parsed["attempts"]) > 1:
            raise ResumeError("Fixed Time producer preserved an unexpected number of interrupted attempts")
        score_evidence = _check_no_scoreless_moves(batch_dir)
        manifest = resume._batch_commit(state, batch_dir, batch_id, str(run_id), parsed)
        resume._record_batch_event(state, chain, state_path, batch_id, manifest)
        if aggregate_pairs(state)["completed_pairs"] != 0:
            raise ResumeError("Fixed Time partial pair was counted before the second color leg")
        report = {
            "run_id": str(run_id),
            "producer_head": harness_sha,
            "mode": MODE,
            "fixed_time_control": "10+1",
            "baseline_sha": BASELINE_SHA,
            "candidate_sha": CANDIDATE_SHA,
            "fastchess_version": identity["fastchess_version"],
            "fastchess_binary_sha256": identity["fastchess_binary_sha256"],
            "protocol": identity["protocol"],
            "shared_uci_sha256": identity["shared_uci_sha256"],
            "overlay_blob_sha": overlay["overlay_blob_sha"],
            "overlay_sha256": overlay["overlay_sha256"],
            "opening_sha256": identity["opening_sha256"],
            "opening_order_sha256": identity["opening_order_sha256"],
            "finished_games": parsed["finished_games"],
            "started_games": parsed["started_games"],
            "aborted_games": parsed["aborted_games"],
            "pair_count_before_repair": state["completed_pairs"],
            "batch_manifest_sha256": resume.hash_manifest(manifest),
            "score_and_raw_evidence": score_evidence,
        }
        resume._json_write(root / "producer-report.json", report)
        resume.write_artifact_manifest(root)
        resume.verify_artifact_manifest(root)
        return report
    finally:
        bench.remove_engine_worktrees(worktrees)
        shutil.rmtree(worktree_root, ignore_errors=True)


def consume(*, binary: Path, root: Path, output_root: Path, run_id: str) -> dict[str, Any]:
    root = root.resolve()
    output_root = output_root.resolve()
    resume.verify_artifact_manifest(root)
    if output_root.exists():
        raise FileExistsError(f"Refusing to overwrite Fixed Time consumer root: {output_root}")
    shutil.copytree(root, output_root)
    root = output_root
    state_path = root / "state.json"
    chain = root / "events.chain.ndjson"
    raw = _json(state_path)
    identity = raw.get("identity")
    if not isinstance(identity, dict) or identity.get("mode") != MODE:
        raise ResumeError("Producer Artifact is not the pinned Fixed Time 10+1 experiment")
    _git("diff", "--exit-code", identity["harness_sha"], "HEAD", "--", *PROTECTED_HARNESS_PATHS)

    opening_lines = [line.strip() for line in (root / "openings.epd").read_text(encoding="utf-8").splitlines() if line.strip()]
    rebuilt_identity = build_experiment_identity(
        harness_sha=identity["harness_sha"],
        shared_uci_bytes=(ROOT / "pychess_engine" / "uci.py").read_bytes(),
        fastchess_version=resume._version(binary),
        fastchess_binary=binary,
        opening_epd_lines=opening_lines,
        mode=MODE,
    )
    if rebuilt_identity != identity:
        raise ResumeError("Fixed Time Consumer identity differs from Producer")
    if (
        identity["baseline_sha"] != BASELINE_SHA
        or identity["candidate_sha"] != CANDIDATE_SHA
        or identity["shared_uci_sha256"] != EXPECTED_OVERLAY_SHA256
        or identity["protocol"] != PROTOCOL
    ):
        raise ResumeError("Fixed Time engine identity, overlay or protocol changed")

    state = load_state(state_path, rebuilt_identity)
    verify_event_chain(chain, state)
    pair_id, pair = resume._single_partial_pair(state)
    if pair_id != 1 or set(pair["games"]) != {"candidate_white"}:
        raise ResumeError("Fixed Time Consumer expected only the saved Candidate-White leg")
    first_before = copy.deepcopy(pair["games"]["candidate_white"])
    first_batch_id = first_before["batch_id"]
    first_batch_dir = root / "batches" / first_batch_id
    first_raw_hashes = {
        "pgn": file_sha256(first_batch_dir / "games.pgn"),
        "events": file_sha256(first_batch_dir / "events.ndjson"),
    }
    first_score_evidence = _check_no_scoreless_moves(first_batch_dir)

    order_lines = fastchess_opening_order(opening_lines, OPENING_SEED)
    if sha256_bytes(order_lines[pair_id - 1].encode("utf-8")) != pair["opening_sha256"]:
        raise ResumeError("Fixed Time repair opening does not match the original pair")
    repair_opening = root / "repair-opening.epd"
    repair_opening.write_text(order_lines[pair_id - 1] + "\n", encoding="utf-8")
    process_state = new_state(identity)
    repair_id = "batch-fixed-time-repair-0001"
    repair_dir = root / "batches" / repair_id
    worktree_root = Path(tempfile.mkdtemp(prefix="search61-fixed-time-consumer-worktrees-"))
    worktrees: list[Path] = []
    try:
        baseline_dir, candidate_dir, overlay, worktrees = _open_worktrees(identity, worktree_root)
        process, parsed = _make_fixed_time_batch(
            binary=binary, state=process_state, batch_dir=repair_dir,
            baseline_dir=baseline_dir, candidate_dir=candidate_dir,
            opening_file=repair_opening, rounds=1, games=1,
            reverse=True, sprt_enabled=False, random_openings=False,
            pair_override=pair_id, expected_candidate_color="candidate_black",
        )
        if process["returncode"] != 0 or parsed["started_games"] != 1 or parsed["finished_games"] != 1:
            raise ResumeError("Fixed Time repair did not complete exactly one missing game")
        if parsed["aborted_games"] or parsed["attempts"] or len(parsed["legs"]) != 1:
            raise ResumeError("Fixed Time repair contains an aborted, missing or extra game")
        if parsed["legs"][0]["candidate_color"] != "candidate_black":
            raise ResumeError("Fixed Time repair did not play the missing Candidate-Black color")
        repair_score_evidence = _check_no_scoreless_moves(repair_dir)
        manifest = resume._batch_commit(state, repair_dir, repair_id, str(run_id), parsed)
        resume._record_batch_event(state, chain, state_path, repair_id, manifest)
        summary = aggregate_pairs(state)
        if summary["completed_pairs"] != 1 or summary["games"] != 2:
            raise ResumeError("Fixed Time pair was not counted once after both color games")
        if state["pairs"]["1"]["games"]["candidate_white"] != first_before:
            raise ResumeError("Fixed Time repair altered the previously completed game record")
        if set(state["pairs"]["1"]["games"]) != {"candidate_white", "candidate_black"}:
            raise ResumeError("Fixed Time pair does not contain both Candidate colors")
        if (
            file_sha256(first_batch_dir / "games.pgn") != first_raw_hashes["pgn"]
            or file_sha256(first_batch_dir / "events.ndjson") != first_raw_hashes["events"]
        ):
            raise ResumeError("Fixed Time Producer PGN/NDJSON bytes changed after restoration")
        verify_event_chain(chain, state)
        resume.verify_batch_manifest(first_batch_dir)
        resume.verify_batch_manifest(repair_dir)
        resume.write_artifact_manifest(root)
        resume.verify_artifact_manifest(root)
        report = {
            "producer_run_id": _json(root / "producer-report.json")["run_id"],
            "consumer_run_id": str(run_id),
            "consumer_head": _git("rev-parse", "HEAD"),
            "mode": MODE,
            "fixed_time_control": "10+1",
            "baseline_sha": BASELINE_SHA,
            "candidate_sha": CANDIDATE_SHA,
            "fastchess_version": identity["fastchess_version"],
            "fastchess_binary_sha256": identity["fastchess_binary_sha256"],
            "shared_uci_sha256": identity["shared_uci_sha256"],
            "overlay_blob_sha": overlay["overlay_blob_sha"],
            "overlay_sha256": overlay["overlay_sha256"],
            "threads": 1,
            "hash_mb": 32,
            "first_game_not_replayed": True,
            "first_game_record_unchanged": True,
            "first_game_pgn_sha256_unchanged": first_raw_hashes["pgn"],
            "first_game_events_sha256_unchanged": first_raw_hashes["events"],
            "first_game_score_check": first_score_evidence,
            "repair_started_games": parsed["started_games"],
            "repair_finished_games": parsed["finished_games"],
            "repair_aborted_games": parsed["aborted_games"],
            "repair_score_check": repair_score_evidence,
            "started_games_across_both_artifacts": (
                first_score_evidence["game_started_events"] + repair_score_evidence["game_started_events"]
            ),
            "finished_games_across_both_artifacts": (
                first_score_evidence["game_finished_events"] + repair_score_evidence["game_finished_events"]
            ),
            "pgn_games_across_both_artifacts": (
                first_score_evidence["pgn_games"] + repair_score_evidence["pgn_games"]
            ),
            "completed_pairs": summary["completed_pairs"],
            "games_counted": summary["games"],
            "pentanomial_counts": summary["pentanomial_counts"],
            "decision": summary["decision"],
            "llr_hex": summary["log_likelihood_hex"],
            "no_info_line_warning": False,
            "all_move_events_have_score": True,
            "protocol_or_resource_changed": False,
            "strength_or_elo_conclusion": "NOT CLAIMED",
            "repair_manifest_sha256": resume.hash_manifest(manifest),
            "state_sha256": state["state_sha256"],
        }
        resume._json_write(root / "fixed-time-consumer-report.json", report)
        resume.write_artifact_manifest(root)
        resume.verify_artifact_manifest(root)
        return report
    finally:
        bench.remove_engine_worktrees(worktrees)
        shutil.rmtree(worktree_root, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    producer = sub.add_parser("produce")
    producer.add_argument("--fastchess", type=Path, required=True)
    producer.add_argument("--root", type=Path, required=True)
    producer.add_argument("--harness-sha", required=True)
    producer.add_argument("--run-id", required=True)
    consumer = sub.add_parser("consume")
    consumer.add_argument("--fastchess", type=Path, required=True)
    consumer.add_argument("--root", type=Path, required=True)
    consumer.add_argument("--output-root", type=Path, required=True)
    consumer.add_argument("--run-id", required=True)
    args = parser.parse_args()
    try:
        if args.action == "produce":
            report = produce(
                binary=args.fastchess.resolve(), root=args.root,
                harness_sha=args.harness_sha, run_id=args.run_id,
            )
        else:
            report = consume(
                binary=args.fastchess.resolve(), root=args.root,
                output_root=args.output_root, run_id=args.run_id,
            )
        print(json.dumps(report, sort_keys=True, indent=2))
        return 0
    except (OSError, subprocess.CalledProcessError, ResumeError, ValueError) as exc:
        try:
            out = args.root if args.action == "produce" else args.output_root
            if out.exists():
                resume._json_write(out / "fixed-time-failure.json", {
                    "run_id": args.run_id, "error_type": type(exc).__name__, "error": str(exc),
                    "tested_head": _git("rev-parse", "HEAD"),
                })
        except Exception:
            pass
        print(f"SEARCH-61 Fixed Time {args.action} failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
