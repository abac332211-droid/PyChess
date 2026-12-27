#!/usr/bin/env python3
"""Operational SEARCH-61 batch/resume integration driver.

This driver is deliberately scoped to bounded protocol/recovery checks. It refuses
to run more than the explicit small integration-test pair count and never launches
the 640-pair strength tournament.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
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

import chess

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import benchmark_engine_ab as bench
from tools.search61_fastchess_gate import launch_fastchess
from tools.search61_position_identity import canonical_epd_identity, source_epd_identity
from tools.benchmark_engine_ab_resume import (
    BASELINE_SHA,
    CANDIDATE_SHA,
    OPENING_SEED,
    PROTOCOL,
    REQUIRED_FILES,
    ResumeError,
    aggregate_pairs,
    append_event,
    atomic_write_json,
    build_experiment_identity,
    create_batch_manifest,
    fastchess_opening_order,
    file_sha256,
    get_experiment_id,
    hash_manifest,
    import_verified_batch,
    load_state,
    make_fastchess_stats_config,
    new_state,
    record_pair_attempt,
    sha256_bytes,
    verify_batch_manifest,
    verify_event_chain,
)

ENGINE_NAMES = ("PyChess-candidate", "PyChess-baseline")
MAX_INTEGRATION_PAIRS = 1
ARTIFACT_MANIFEST = "artifact-manifest.json"


def _json_write(path: Path, value: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, value)


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout.strip()


def _version(binary: Path) -> str:
    result = subprocess.run(
        [str(binary), "-version"], cwd=ROOT, check=True,
        capture_output=True, text=True,
    )
    return (result.stdout + result.stderr).strip()


def _engine_config(name: str, directory: Path, mode: str) -> dict[str, Any]:
    if mode not in ("fixed_nodes", "fixed_time"):
        raise ResumeError(f"Unsupported SEARCH-61 mode: {mode}")

    limit: dict[str, Any] = {
        "nodes": 100000 if mode == "fixed_nodes" else 0,
        "plies": 0,
    }
    if mode == "fixed_time":
        limit["tc"] = {
            "increment": 1000,
            "fixed_time": 0,
            "time": 10000,
            "moves": 0,
            "timemargin": 0,
        }

    return {
        "name": name,
        "dir": str(directory.resolve()),
        "cmd": sys.executable,
        "args": "engine.py",
        "restart": False,
        "options": [["Hash", "32"], ["OwnBook", "false"], ["Threads", "1"]],
        "limit": limit,
        "variant": 0,
    }


def _base_config(
    *,
    state: dict[str, Any],
    baseline_dir: Path,
    candidate_dir: Path,
    opening_file: Path,
    output_dir: Path,
    mode: str,
    rounds: int,
    games: int,
    reverse: bool = False,
    sprt_enabled: bool = True,
    random_openings: bool = True,
) -> dict[str, Any]:
    if mode not in ("fixed_nodes", "fixed_time"):
        raise ResumeError(f"Unsupported SEARCH-61 mode: {mode}")
    if mode == "fixed_nodes":
        if PROTOCOL["fixed_nodes_per_move"] != 100000:
            raise ResumeError("Pinned Fixed Nodes budget has changed")
    elif PROTOCOL["fixed_time_control"] != "10+1":
        raise ResumeError("Pinned Fixed Time control has changed")
    output_dir.mkdir(parents=True, exist_ok=True)
    candidate = _engine_config("PyChess-candidate", candidate_dir, mode)
    baseline = _engine_config("PyChess-baseline", baseline_dir, mode)
    template = {"engines": [candidate, baseline], "stats": {}}
    config: dict[str, Any] = {
        "resign": {"move_count": 0, "score": 0, "twosided": False, "enabled": False},
        "draw": {"move_number": 0, "move_count": 0, "score": 0, "enabled": False},
        "maxmoves": {"move_count": bench.MAX_MOVES, "enabled": True},
        "tb_adjudication": {
            "syzygy_dirs": "", "max_pieces": 0, "ignore_50_move_rule": False, "enabled": False,
        },
        "opening": {
            "file": str(opening_file.resolve()),
            "format": 0,
            "order": 0 if random_openings else 1,
            "plies": -1,
            "start": 1,
        },
        "pgn": {
            "additional_lines_rgx": [],
            "event_name": "PyChess SEARCH-61 resumability integration",
            "site": "GitHub Actions",
            "file": str((output_dir / "games.pgn").resolve()),
            "notation": 2,
            "append_file": False,
            "track_nodes": True,
            "track_seldepth": False,
            "track_nps": True,
            "track_hashfull": True,
            "track_tbhits": False,
            "track_timeleft": True,
            "track_latency": True,
            "track_pv": True,
            "min": False,
            "crc": False,
        },
        "epd": {"file": "", "append_file": False},
        "sprt": {
            "alpha": 0.05, "beta": 0.05, "elo0": 0.0, "elo1": 2.0,
            "model": "logistic", "enabled": bool(sprt_enabled),
        },
        "config_name": str((output_dir / "config.output.json").resolve()),
        "output": 0,
        "seed": OPENING_SEED,
        "variant": 0,
        "type": 0,
        "gauntlet_seeds": 1,
        "ratinginterval": 1,
        "scoreinterval": 1,
        "wait": 0,
        "autosaveinterval": 1,
        "games": games,
        "rounds": rounds,
        "concurrency": 1,
        "force_concurrency": False,
        "recover": False,
        "noswap": False,
        "reverse": bool(reverse),
        "report_penta": True,
        "affinity": False,
        "check_mate_pvs": False,
        "show_latency": True,
        "log": {
            "file": str((output_dir / "fastchess.log").resolve()),
            "append_file": False,
            "level": 2,
            "compress": False,
            "realtime": True,
            "engine_coms": True,
        },
        "engines": [candidate, baseline],
        "stats": {},
    }
    # The external pair ledger is authoritative. Fastchess receives only
    # complete pairs, reconstructed in Candidate's exact first-engine perspective.
    config = make_fastchess_stats_config(config, state)
    if not sprt_enabled:
        config["sprt"]["enabled"] = False
    return config


def _command(binary: Path, config_path: Path, events_path: Path) -> list[str]:
    return [
        str(binary.resolve()),
        "-config", f"file={config_path.resolve()}",
        "-events", f"file={events_path.resolve()}", "info=true", "interval=250",
        "-strict",
    ]


def _read_event_lines(path: Path, *, allow_torn_tail: bool = False) -> list[dict[str, Any]]:
    if not path.is_file():
        raise ResumeError(f"Fastchess event stream is missing: {path}")
    raw = path.read_bytes()
    if raw and not raw.endswith(b"\n") and not allow_torn_tail:
        raise ResumeError("Fastchess NDJSON stream has an incomplete final line")
    lines = raw.splitlines()
    if raw and not raw.endswith(b"\n"):
        lines = lines[:-1]
    events: list[dict[str, Any]] = []
    for number, line in enumerate(lines, 1):
        try:
            event = json.loads(line)
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ResumeError(f"Malformed Fastchess NDJSON line {number}: {exc}") from exc
        if not isinstance(event, dict) or not isinstance(event.get("event"), str):
            raise ResumeError(f"Invalid Fastchess event shape at line {number}")
        events.append(event)
    return events


def run_fastchess(
    binary: Path,
    config: dict[str, Any],
    output_dir: Path,
    *,
    stop_after_finished: int | None = None,
    timeout_seconds: int = 1200,
    allow_nonzero: bool = False,
) -> dict[str, Any]:
    output_dir = Path(output_dir)
    if output_dir.exists() and any(output_dir.iterdir()):
        raise FileExistsError(f"Refusing to overwrite existing batch evidence: {output_dir}")
    output_dir.mkdir(parents=True, exist_ok=True)
    config_path = output_dir / "config.input.json"
    events_path = output_dir / "events.ndjson"
    stdout_path = output_dir / "stdout.txt"
    stderr_path = output_dir / "stderr.txt"
    _json_write(config_path, config)
    command = _command(binary, config_path, events_path)
    _json_write(output_dir / "command.json", {"argv": command, "cwd": str(ROOT)})
    started_at = time.monotonic()
    interrupted_intentionally = False
    timed_out = False
    with stdout_path.open("x", encoding="utf-8") as stdout_file, stderr_path.open(
        "x", encoding="utf-8"
    ) as stderr_file:
        with launch_fastchess(
            command, cwd=ROOT, output_dir=output_dir,
            stdout=stdout_file, stderr=stderr_file, text=True,
            env={**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1"},
        ) as process:
            deadline = started_at + timeout_seconds
            while process.poll() is None:
                if stop_after_finished is not None and events_path.is_file():
                    try:
                        events = _read_event_lines(events_path, allow_torn_tail=True)
                        finished_count = sum(event["event"] == "game_finished" for event in events)
                        if finished_count >= stop_after_finished:
                            # SIGTERM is Fastchess's documented graceful interruption signal.
                            process.send_signal(signal.SIGTERM)
                            interrupted_intentionally = True
                            break
                    except ResumeError:
                        # The writer may be in the middle of one record; retry until newline.
                        pass
                if time.monotonic() >= deadline:
                    timed_out = True
                    process.send_signal(signal.SIGTERM)
                    break
                time.sleep(0.01)
            try:
                returncode = process.wait(timeout=45)
            except subprocess.TimeoutExpired:
                process.kill()
                returncode = process.wait()
                timed_out = True

    stdout = stdout_path.read_text(encoding="utf-8", errors="replace")
    stderr = stderr_path.read_text(encoding="utf-8", errors="replace")
    if timed_out:
        raise ResumeError("Fastchess batch timed out; raw evidence is retained but not accepted")
    if stop_after_finished is None and returncode != 0 and not allow_nonzero:
        raise ResumeError(f"Fastchess exited with {returncode}; raw evidence is retained")
    if stop_after_finished is not None and not interrupted_intentionally:
        raise ResumeError("Fastchess exited before reaching the intentional interruption point")
    if not (output_dir / "config.output.json").is_file():
        raise ResumeError("Fastchess did not persist config.output.json")
    if not (output_dir / "fastchess.log").is_file():
        raise ResumeError("Fastchess did not create fastchess.log")
    return {
        "returncode": returncode,
        "interrupted_intentionally": interrupted_intentionally,
        "elapsed_seconds": time.monotonic() - started_at,
        "stdout_bytes": len(stdout.encode("utf-8")),
        "stderr_bytes": len(stderr.encode("utf-8")),
    }


def _candidate_color_slot(
    started: dict[str, Any], finished: dict[str, Any],
) -> tuple[str, str] | None:
    """Translate Fastchess's physical color into the durable Candidate color slot."""
    outcome = bench._candidate_game_outcome(started, finished)
    if outcome is None:
        return None
    engine_color, result = outcome
    return ("candidate_white" if engine_color == "white" else "candidate_black", result)


def parse_fastchess_batch(
    batch_dir: Path,
    identity: dict[str, Any],
    *,
    pair_override: int | None = None,
    expected_candidate_color: str | None = None,
    opening_epd_lines: list[str] | None = None,
) -> dict[str, Any]:
    """Parse Fastchess evidence against pinned source EPD and canonical legal positions."""
    batch_dir = Path(batch_dir)
    expected_openings: dict[int, str] = {}
    if opening_epd_lines is not None:
        if len(opening_epd_lines) == 640:
            ordered_openings = fastchess_opening_order(opening_epd_lines, OPENING_SEED)
            for index, line in enumerate(ordered_openings, 1):
                if len(line.split()) != 4:
                    raise ResumeError(f"Pinned opening {index} is not a four-field EPD")
                if sha256_bytes(line.encode("utf-8")) != identity["opening_order"][index - 1]:
                    raise ResumeError(f"Pinned opening source SHA differs at pair {index}")
                expected_openings[index] = line
        elif len(opening_epd_lines) == 1 and pair_override is not None:
            line = opening_epd_lines[0]
            if len(line.split()) != 4:
                raise ResumeError("Single repair opening is not a four-field EPD")
            if sha256_bytes(line.encode("utf-8")) != identity["opening_order"][pair_override - 1]:
                raise ResumeError(f"Single repair opening source SHA differs at pair {pair_override}")
            expected_openings[pair_override] = line
        else:
            raise ResumeError("Parser requires the complete 640-line EPD suite or one explicit repair EPD")
    events = _read_event_lines(batch_dir / "events.ndjson")
    started_events = [event for event in events if event["event"] == "game_started"]
    finished_events = [event for event in events if event["event"] == "game_finished"]
    aborted_events = [event for event in events if event["event"] == "game_aborted"]
    starts: dict[int, dict[str, Any]] = {}
    finishes: dict[int, dict[str, Any]] = {}
    aborted: dict[int, dict[str, Any]] = {}
    for event in started_events:
        gid = event.get("game")
        if isinstance(gid, bool) or not isinstance(gid, int) or gid in starts:
            raise ResumeError(f"Duplicate/invalid Fastchess game_started ID: {gid!r}")
        starts[gid] = event
    for event in finished_events:
        gid = event.get("game")
        if isinstance(gid, bool) or not isinstance(gid, int) or gid in finishes:
            raise ResumeError(f"Duplicate/invalid Fastchess game_finished ID: {gid!r}")
        finishes[gid] = event
    for event in aborted_events:
        gid = event.get("game")
        if isinstance(gid, bool) or not isinstance(gid, int) or gid in aborted:
            raise ResumeError(f"Duplicate/invalid Fastchess game_aborted ID: {gid!r}")
        aborted[gid] = event
    if not starts or not finishes:
        raise ResumeError("Batch contains no complete Fastchess game")
    if not set(finishes).issubset(starts):
        raise ResumeError("Fastchess finished a game that was never started")
    pgn_games, pgn_errors = bench._parse_uci_pgn_file(batch_dir / "games.pgn")
    if pgn_errors:
        raise ResumeError("PGN validation failed: " + "; ".join(pgn_errors))
    if set(pgn_games) != set(finishes):
        raise ResumeError("PGN GameId set does not exactly match game_finished events")

    moves_by_game: dict[int, list[dict[str, Any]]] = {}
    for event in events:
        if event["event"] == "move":
            gid = event.get("game")
            if isinstance(gid, bool) or not isinstance(gid, int) or gid not in starts:
                raise ResumeError(f"Move event references unknown game {gid!r}")
            moves_by_game.setdefault(gid, []).append(event)

    legs: list[dict[str, Any]] = []
    leg_summaries: list[dict[str, Any]] = []
    for gid, finish in sorted(finishes.items()):
        start = starts[gid]
        if {start.get("white"), start.get("black")} != set(ENGINE_NAMES):
            raise ResumeError(f"Game {gid} does not contain the pinned Candidate/Baseline")
        start_fen = start.get("start_fen")
        if not isinstance(start_fen, str):
            raise ResumeError(f"Game {gid} has no start FEN")
        pgn_game = pgn_games[gid]
        headers = pgn_game["headers"]
        if headers.get("White") != start.get("white") or headers.get("Black") != start.get("black"):
            raise ResumeError(f"Game {gid} PGN colors disagree with NDJSON")
        if headers.get("FEN") not in (None, start_fen):
            raise ResumeError(f"Game {gid} PGN FEN disagrees with NDJSON")
        if headers.get("Result") != finish.get("result") or pgn_game.get("movetext_result") != finish.get("result"):
            raise ResumeError(f"Game {gid} PGN result disagrees with NDJSON")
        if finish.get("pgn_game_id") != gid:
            raise ResumeError(f"Game {gid} PGN GameId tag is not linked to NDJSON")

        board = chess.Board(start_fen)
        if not board.is_valid():
            raise ResumeError(f"Game {gid} starts from an invalid FEN")
        move_events = moves_by_game.get(gid, [])
        pgn_moves = pgn_game["moves"]
        if [item.get("move") for item in move_events] != pgn_moves:
            raise ResumeError(f"Game {gid} PGN move list differs from NDJSON")
        if len(move_events) != finish.get("plies"):
            raise ResumeError(f"Game {gid} move count disagrees with game_finished.plies")
        for ply, move_event in enumerate(move_events, 1):
            move_text = move_event.get("move")
            if move_event.get("ply") != ply or move_event.get("legal") is not True:
                raise ResumeError(f"Game {gid} has an invalid NDJSON move event at ply {ply}")
            try:
                move = chess.Move.from_uci(str(move_text))
            except ValueError as exc:
                raise ResumeError(f"Game {gid} has malformed UCI move at ply {ply}") from exc
            if not board.is_legal(move):
                raise ResumeError(f"Game {gid} has illegal UCI move at ply {ply}")
            board.push(move)
            if move_event.get("fen") != board.fen(en_passant="legal"):
                raise ResumeError(f"Game {gid} replay FEN mismatch at ply {ply}")
        outcome_errors = bench.validate_replayed_game_outcome(board, finish, gid)
        if outcome_errors:
            raise ResumeError("Final chess outcome validation failed: " + "; ".join(outcome_errors))

        candidate = _candidate_color_slot(start, finish)
        if candidate is None:
            raise ResumeError(f"Game {gid} cannot be mapped to Candidate perspective")
        color, result = candidate
        pair_id = pair_override if pair_override is not None else start.get("round")
        if isinstance(pair_id, bool) or not isinstance(pair_id, int) or not 1 <= pair_id <= 640:
            raise ResumeError(f"Game {gid} has invalid SEARCH-61 pair ID {pair_id!r}")
        if expected_candidate_color is not None and color != expected_candidate_color:
            raise ResumeError(f"Repair game {gid} used Candidate {color}, expected {expected_candidate_color}")
        if pair_override is None and start.get("round") != pair_id:
            raise ResumeError(f"Game {gid} pair round changed unexpectedly")
        expected_opening_sha = identity["opening_order"][pair_id - 1]
        if opening_epd_lines is None:
            # Legacy parser use without a source suite: retain the exact four-field source comparison.
            epd = source_epd_identity(start_fen)
            opening_sha = sha256_bytes(epd.encode("utf-8"))
            if opening_sha != expected_opening_sha:
                raise ResumeError(f"Game {gid} did not use pinned opening at pair {pair_id}")
        else:
            expected_epd = expected_openings.get(pair_id)
            if expected_epd is None:
                raise ResumeError(f"Pair {pair_id} has no supplied source EPD")
            observed_position = canonical_epd_identity(start_fen)
            expected_position = canonical_epd_identity(expected_epd)
            if observed_position != expected_position:
                raise ResumeError(
                    f"Game {gid} position differs from the pinned EPD after legal-EP normalization: "
                    f"observed={observed_position!r} expected={expected_position!r}"
                )
            # State retains the immutable source EPD hash, not Fastchess's normalized FEN hash.
            opening_sha = expected_opening_sha
        canonical_game_id = 2 * pair_id - 1 if color == "candidate_white" else 2 * pair_id
        legs.append({
            "pair_id": pair_id,
            "candidate_color": color,
            "candidate_result": result,
            "canonical_game_id": canonical_game_id,
            "fastchess_game_id": gid,
            "opening_sha256": opening_sha,
        })
        leg_summaries.append({
            "pair_id": pair_id, "candidate_color": color,
            "candidate_result": result, "canonical_game_id": canonical_game_id,
            "fastchess_game_id": gid, "start_fen": start_fen,
        })

    attempts: list[dict[str, Any]] = []
    for gid, start in sorted(starts.items()):
        if gid in finishes:
            continue
        color = "candidate_white" if start.get("white") == "PyChess-candidate" else (
            "candidate_black" if start.get("black") == "PyChess-candidate" else None
        )
        pair_id = pair_override if pair_override is not None else start.get("round")
        if color is None or isinstance(pair_id, bool) or not isinstance(pair_id, int) or not 1 <= pair_id <= 640:
            raise ResumeError(f"Incomplete game {gid} has unknown pair or Candidate color")
        reason = aborted.get(gid, {}).get("reason")
        observed_fen = str(start.get("start_fen", ""))
        expected_opening_sha = identity["opening_order"][pair_id - 1]
        if opening_epd_lines is None:
            attempt_opening_sha = sha256_bytes(
                source_epd_identity(observed_fen).encode("utf-8")
            )
            if attempt_opening_sha != expected_opening_sha:
                raise ResumeError(f"Incomplete game {gid} did not use the pinned opening at pair {pair_id}")
        else:
            expected_epd = expected_openings.get(pair_id)
            if expected_epd is None or canonical_epd_identity(observed_fen) != canonical_epd_identity(expected_epd):
                raise ResumeError(f"Incomplete game {gid} position differs from its pinned source EPD")
            attempt_opening_sha = expected_opening_sha
        attempts.append({
            "pair_id": pair_id, "candidate_color": color,
            "status": "aborted" if gid in aborted else "not_finished",
            "fastchess_game_id": gid, "reason": reason,
            "opening_sha256": attempt_opening_sha,
        })
    return {
        "started_games": len(starts),
        "finished_games": len(finishes),
        "aborted_games": len(aborted),
        "legs": legs,
        "leg_summaries": leg_summaries,
        "attempts": attempts,
        "tournament_finish_reason": next(
            (event.get("reason") for event in events if event["event"] == "tournament_finished"),
            None,
        ),
    }


def _batch_commit(
    state: dict[str, Any],
    batch_dir: Path,
    batch_id: str,
    run_id: str,
    parsed: dict[str, Any],
) -> dict[str, Any]:
    _json_write(batch_dir / "validation.json", parsed)
    manifest = create_batch_manifest(batch_dir, state["experiment_id"], batch_id)
    import_verified_batch(state, batch_dir, batch_id, run_id, parsed["legs"])
    for attempt in parsed["attempts"]:
        record_pair_attempt(
            state, attempt["pair_id"], attempt["opening_sha256"],
            attempt["candidate_color"], batch_id, attempt["status"],
            fastchess_game_id=attempt["fastchess_game_id"], reason=attempt["reason"],
        )
    _validate_snapshot_event_order(state, batch_dir, batch_id, manifest)
    return manifest


def _validate_snapshot_event_order(
    state: dict[str, Any], batch_dir: Path, batch_id: str, manifest: dict[str, Any],
) -> None:
    # Persist the pair ledger before appending the journal event. If a runner dies
    # between these writes, reconcile_event_chain accepts only this verified event.
    state["status"] = "partial" if any(p["status"] == "partial" for p in state["pairs"].values()) else "ready"
    return None


def write_artifact_manifest(root: Path) -> dict[str, Any]:
    files = {}
    for path in sorted(root.rglob("*")):
        if path.name == ARTIFACT_MANIFEST:
            continue
        if path.is_symlink():
            raise ResumeError(f"Artifact contains a symbolic link: {path}")
        if path.is_dir():
            continue
        if not path.is_file():
            raise ResumeError(f"Artifact contains a non-regular path: {path}")
        relative = path.relative_to(root).as_posix()
        files[relative] = {"sha256": file_sha256(path), "size": path.stat().st_size}
    manifest = {"schema_version": 1, "files": files, "file_count": len(files)}
    _json_write(root / ARTIFACT_MANIFEST, manifest)
    return manifest


def verify_artifact_manifest(root: Path) -> dict[str, Any]:
    try:
        manifest = json.loads((root / ARTIFACT_MANIFEST).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ResumeError(f"Cannot read root Artifact Manifest: {exc}") from exc
    if manifest.get("schema_version") != 1 or not isinstance(manifest.get("files"), dict):
        raise ResumeError("Invalid root Artifact Manifest schema")
    entries = list(root.rglob("*"))
    if any(path.is_symlink() for path in entries):
        raise ResumeError("Root Artifact contains a symbolic link")
    actual = {
        path.relative_to(root).as_posix(): path
        for path in entries if path.is_file() and path.name != ARTIFACT_MANIFEST
    }
    if set(actual) != set(manifest["files"]):
        raise ResumeError("Root Artifact Manifest inventory mismatch")
    for name, record in manifest["files"].items():
        path = actual[name]
        if path.is_symlink() or path.stat().st_size != record.get("size") or file_sha256(path) != record.get("sha256"):
            raise ResumeError(f"Root Artifact integrity failure: {name}")
    return manifest


def _record_batch_event(
    state: dict[str, Any], chain: Path, state_path: Path,
    batch_id: str, manifest: dict[str, Any],
) -> None:
    atomic_write_json(state_path, state)
    append_event(chain, state, {
        "kind": "batch_committed",
        "batch_id": batch_id,
        "manifest_sha256": hash_manifest(manifest),
        "completed_pairs": state["completed_pairs"],
    })
    atomic_write_json(state_path, state)


def _prepare_trial(binary: Path, root: Path, harness_sha: str):
    opening_lines, _ = bench.build_opening_epd(OPENING_SEED)
    opening_path = root / "openings.epd"
    opening_path.parent.mkdir(parents=True, exist_ok=True)
    opening_path.write_text("\n".join(opening_lines) + "\n", encoding="utf-8")
    fastchess_version = _version(binary)
    identity = build_experiment_identity(
        harness_sha=harness_sha,
        shared_uci_bytes=(ROOT / "pychess_engine" / "uci.py").read_bytes(),
        fastchess_version=fastchess_version,
        fastchess_binary=binary,
        opening_epd_lines=opening_lines,
        mode="fixed_nodes",
    )
    if file_sha256(opening_path) != identity["opening_sha256"]:
        raise ResumeError("Opening file does not match pinned opening-set SHA256")
    order_lines = fastchess_opening_order(opening_lines, OPENING_SEED)
    return identity, opening_path, order_lines


def _make_batch(
    *,
    binary: Path, state: dict[str, Any], batch_dir: Path, batch_id: str,
    baseline_dir: Path, candidate_dir: Path, opening_file: Path,
    rounds: int = 1, games: int = 2, reverse: bool = False,
    sprt_enabled: bool = True, random_openings: bool = True,
    stop_after_finished: int | None = None,
    pair_override: int | None = None,
    expected_candidate_color: str | None = None,
    allow_nonzero: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    config = _base_config(
        state=state, baseline_dir=baseline_dir, candidate_dir=candidate_dir,
        opening_file=opening_file, output_dir=batch_dir, mode="fixed_nodes",
        rounds=rounds, games=games, reverse=reverse, sprt_enabled=sprt_enabled,
        random_openings=random_openings,
    )
    process_result = run_fastchess(
        binary, config, batch_dir, stop_after_finished=stop_after_finished,
        timeout_seconds=1800, allow_nonzero=allow_nonzero,
    )
    parsed = parse_fastchess_batch(
        batch_dir, state["identity"],
        pair_override=(pair_override if pair_override is not None else (1 if games == 1 else None)),
        expected_candidate_color=(expected_candidate_color if expected_candidate_color is not None else ("black" if reverse and games == 1 else "white" if games == 1 else None)),
        opening_epd_lines=opening_file.read_text(encoding="utf-8").splitlines(),
    )
    if stop_after_finished is not None and parsed["finished_games"] != stop_after_finished:
        raise ResumeError("Intentional interruption did not stop at the exact requested completed-game count")
    if games == 2 and parsed["finished_games"] == 2 and parsed["attempts"]:
        raise ResumeError("A supposedly complete paired batch retained incomplete game attempts")
    return process_result, parsed


def produce_cross_run_artifact(
    *, binary: Path, output_root: Path, harness_sha: str, run_id: str,
) -> None:
    output_root = Path(output_root)
    if output_root.exists() and any(output_root.iterdir()):
        raise FileExistsError(f"Refusing to overwrite producer Artifact directory: {output_root}")
    output_root.mkdir(parents=True, exist_ok=True)
    identity, openings_file, order_lines = _prepare_trial(binary, output_root, harness_sha)
    state = new_state(identity)
    chain = output_root / "events.chain.ndjson"
    chain.write_bytes(b"")
    worktree_root = Path(tempfile.mkdtemp(prefix="search61-producer-worktrees-"))
    worktrees: list[Path] = []
    try:
        baseline_dir = bench.add_verified_worktree(worktree_root / "baseline", BASELINE_SHA)
        worktrees.append(baseline_dir)
        candidate_dir = bench.add_verified_worktree(worktree_root / "candidate", CANDIDATE_SHA)
        worktrees.append(candidate_dir)
        overlay = bench.apply_shared_protocol_overlay(
            baseline_dir, candidate_dir, ROOT / "pychess_engine" / "uci.py",
            baseline_uci_blob_sha=identity["baseline_uci_blob_sha"],
            candidate_uci_blob_sha=identity["candidate_uci_blob_sha"],
        )
        if overlay["overlay_sha256"] != identity["shared_uci_sha256"]:
            raise ResumeError("Producer Shared Protocol Overlay SHA changed")

        reference_state = new_state(identity)
        reference_dir = output_root / "reference"
        ref_process, ref_parsed = _make_batch(
            binary=binary, state=reference_state, batch_dir=reference_dir,
            batch_id="batch-reference", baseline_dir=baseline_dir, candidate_dir=candidate_dir,
            opening_file=openings_file, rounds=1, games=2,
        )
        if ref_process["returncode"] != 0 or ref_parsed["finished_games"] != 2 or len(ref_parsed["legs"]) != 2:
            raise ResumeError("Continuous Fastchess reference pair did not finish exactly two games")
        _json_write(reference_dir / "validation.json", ref_parsed)
        ref_manifest = create_batch_manifest(reference_dir, reference_state["experiment_id"], "batch-reference")
        import_verified_batch(reference_state, reference_dir, "batch-reference", run_id, ref_parsed["legs"])
        reference_summary = aggregate_pairs(reference_state)
        _json_write(output_root / "reference-summary.json", reference_summary)
        _json_write(output_root / "overlay.json", overlay)

        partial_dir = output_root / "batches" / "batch-partial-0001"
        _, partial_parsed = _make_batch(
            binary=binary, state=state, batch_dir=partial_dir,
            batch_id="batch-partial-0001", baseline_dir=baseline_dir,
            candidate_dir=candidate_dir, opening_file=openings_file,
            rounds=1, games=2, stop_after_finished=1,
        )
        if partial_parsed["finished_games"] != 1 or len(partial_parsed["legs"]) != 1:
            raise ResumeError("Producer did not preserve exactly the first completed color leg")
        if partial_parsed["legs"][0]["candidate_color"] != "candidate_white":
            raise ResumeError("First game of the pinned pair did not have Candidate White")
        partial_manifest = _batch_commit(
            state, partial_dir, "batch-partial-0001", run_id, partial_parsed
        )
        _record_batch_event(state, chain, output_root / "state.json", "batch-partial-0001", partial_manifest)
        atomic_write_json(output_root / "state.json", state)
        verify_event_chain(chain, state)
        if aggregate_pairs(state)["completed_pairs"] != 0:
            raise ResumeError("Partial pair entered Pentanomial before its second color game")
        report = {
            "schema_version": 1,
            "producer_run_id": str(run_id),
            "producer_harness_sha": harness_sha,
            "experiment_id": state["experiment_id"],
            "mode": "fixed_nodes",
            "resource": {"nodes_per_move": 100000, "hash_mb": 32, "threads": 1},
            "continuous_reference": reference_summary,
            "partial_batch": {
                "batch_id": "batch-partial-0001",
                "finished_games": partial_parsed["finished_games"],
                "attempts": partial_parsed["attempts"],
                "state_completed_pairs": state["completed_pairs"],
                "pentanomial_counts": aggregate_pairs(state)["pentanomial_counts"],
            },
            "first_leg_record": state["pairs"]["1"]["games"]["candidate_white"],
            "first_leg_pgn_sha256": state["pairs"]["1"]["games"]["candidate_white"]["evidence"]["pgn_sha256"],
            "first_leg_events_sha256": state["pairs"]["1"]["games"]["candidate_white"]["evidence"]["events_sha256"],
        }
        _json_write(output_root / "producer-report.json", report)
        write_artifact_manifest(output_root)
    finally:
        bench.remove_engine_worktrees(worktrees)
        shutil.rmtree(worktree_root, ignore_errors=True)


def _state_from_reference(
    identity: dict[str, Any], reference_dir: Path, run_id: str,
    opening_epd_lines: list[str],
) -> dict[str, Any]:
    state = new_state(identity)
    parsed = parse_fastchess_batch(reference_dir, identity, opening_epd_lines=opening_epd_lines)
    if parsed["finished_games"] != 2 or len(parsed["legs"]) != 2:
        raise ResumeError("Reference Fastchess batch is not one completed color-swapped pair")
    import_verified_batch(
        state, reference_dir, "batch-reference", run_id, parsed["legs"]
    )
    return state


def _stats_projection(stats: dict[str, Any]) -> dict[str, int]:
    fields = (
        "wins", "losses", "draws", "penta_WW", "penta_WD",
        "penta_WL", "penta_DD", "penta_LD", "penta_LL",
    )
    if not isinstance(stats, dict) or any(
        isinstance(stats.get(field), bool) or not isinstance(stats.get(field), int)
        for field in fields
    ):
        raise ResumeError("Fastchess Candidate Stats schema is invalid")
    return {field: stats[field] for field in fields}


def _single_partial_pair(state: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Return the only durable incomplete pair, rejecting ambiguous state."""
    partial = [
        (int(key), pair) for key, pair in state.get("pairs", {}).items()
        if pair.get("status") == "partial"
    ]
    ambiguous = [
        key for key, pair in state.get("pairs", {}).items()
        if pair.get("status") == "ambiguous"
    ]
    if ambiguous:
        raise ResumeError(f"Quarantined pairs block repair: {ambiguous}")
    if len(partial) != 1:
        raise ResumeError("Exactly one persisted partial pair is required for repair")
    pair_id, pair = partial[0]
    if pair.get("pair_id") != pair_id:
        raise ResumeError("Partial pair record ID differs from its state key")
    return pair_id, pair


def consume_cross_run_artifact(
    *, binary: Path, artifact_root: Path, output_root: Path, run_id: str,
) -> None:
    artifact_root, output_root = Path(artifact_root), Path(output_root)
    verify_artifact_manifest(artifact_root)
    if output_root.exists() and any(output_root.iterdir()):
        raise FileExistsError(f"Refusing to overwrite consumer Artifact directory: {output_root}")
    shutil.copytree(artifact_root, output_root, dirs_exist_ok=True)
    root = output_root
    verify_artifact_manifest(root)
    try:
        producer_report = json.loads((root / "producer-report.json").read_text(encoding="utf-8"))
        original_state = json.loads((root / "state.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ResumeError(f"Producer Artifact metadata is unreadable: {exc}") from exc
    identity = original_state["identity"]
    current_sha = _git("rev-parse", "HEAD")
    for path in (
        "tools/benchmark_engine_ab.py",
        "tools/benchmark_engine_ab_resume.py",
        "tools/search61_resume_runner.py",
        "pychess_engine/uci.py",
    ):
        subprocess.run(
            ["git", "diff", "--exit-code", identity["harness_sha"], current_sha, "--", path],
            cwd=ROOT, check=True, capture_output=True, text=True,
        )
    openings_file = root / "openings.epd"
    opening_lines = openings_file.read_text(encoding="utf-8").splitlines()
    reconstructed = build_experiment_identity(
        harness_sha=identity["harness_sha"],
        shared_uci_bytes=(ROOT / "pychess_engine" / "uci.py").read_bytes(),
        fastchess_version=_version(binary),
        fastchess_binary=binary,
        opening_epd_lines=opening_lines,
        mode="fixed_nodes",
    )
    if reconstructed != identity:
        raise ResumeError("Reconstructed Baseline/Candidate/Harness/UCI/opening/Fastchess identity differs")
    state_path = root / "state.json"
    state = load_state(state_path, reconstructed)
    chain = root / "events.chain.ndjson"
    verify_event_chain(chain, state)
    partial_dir = root / "batches" / "batch-partial-0001"
    verify_batch_manifest(partial_dir, state["experiment_id"])
    reference_dir = root / "reference"
    reference_manifest = verify_batch_manifest(reference_dir, state["experiment_id"])
    reference_state = _state_from_reference(
        identity, reference_dir, producer_report["producer_run_id"], opening_lines
    )
    reference_summary = aggregate_pairs(reference_state)
    actual_config = json.loads((reference_dir / "config.output.json").read_text(encoding="utf-8"))
    rebuilt_reference_config = make_fastchess_stats_config(actual_config, reference_state)
    candidate_stats = "PyChess-candidate vs PyChess-baseline"
    expected_reference_stats = _stats_projection(actual_config["stats"][candidate_stats])
    rebuilt_reference_stats = _stats_projection(rebuilt_reference_config["stats"][candidate_stats])
    if expected_reference_stats != rebuilt_reference_stats:
        raise ResumeError("Continuous Fastchess config stats differ from Candidate pair-ledger reconstruction")

    if state["completed_pairs"] != 0:
        raise ResumeError("Producer Artifact unexpectedly contains a completed pair before repair")
    actual_pair_id, partial_pair = _single_partial_pair(state)
    if not isinstance(partial_pair, dict) or set(partial_pair["games"]) != {"candidate_white"}:
        raise ResumeError("Producer Artifact does not contain exactly the first Candidate-White leg")
    first_leg_before = copy.deepcopy(partial_pair["games"]["candidate_white"])
    if aggregate_pairs(state)["completed_pairs"] != 0:
        raise ResumeError("Partial first leg was included in Pentanomial before repair")

    order_lines = fastchess_opening_order(opening_lines, OPENING_SEED)
    repair_opening = output_root / "repair-opening.epd"
    repair_opening.parent.mkdir(parents=True, exist_ok=True)
    repair_opening.write_text(order_lines[0] + "\n", encoding="utf-8")
    baseline_dir = candidate_dir = None
    worktree_root = Path(tempfile.mkdtemp(prefix="search61-consumer-worktrees-"))
    worktrees: list[Path] = []
    try:
        baseline_dir = bench.add_verified_worktree(worktree_root / "baseline", BASELINE_SHA)
        worktrees.append(baseline_dir)
        candidate_dir = bench.add_verified_worktree(worktree_root / "candidate", CANDIDATE_SHA)
        worktrees.append(candidate_dir)
        overlay = bench.apply_shared_protocol_overlay(
            baseline_dir, candidate_dir, ROOT / "pychess_engine" / "uci.py",
            baseline_uci_blob_sha=identity["baseline_uci_blob_sha"],
            candidate_uci_blob_sha=identity["candidate_uci_blob_sha"],
        )
        if overlay["overlay_sha256"] != identity["shared_uci_sha256"]:
            raise ResumeError("Consumer Shared Protocol Overlay differs from producer")
        repair_id = "batch-repair-0001"
        repair_dir = output_root / "batches" / repair_id
        process_result, repair_parsed = _make_batch(
            binary=binary, state=new_state(identity), batch_dir=repair_dir,
            batch_id=repair_id, baseline_dir=baseline_dir, candidate_dir=candidate_dir,
            opening_file=repair_opening, rounds=1, games=1,
            reverse=True, sprt_enabled=False, random_openings=False,
            pair_override=actual_pair_id,
            expected_candidate_color="candidate_black",
        )
        if process_result["returncode"] != 0 or repair_parsed["finished_games"] != 1:
            raise ResumeError("Consumer did not complete exactly one missing Candidate-Black game")
        if repair_parsed["started_games"] != 1 or repair_parsed["legs"][0]["candidate_color"] != "candidate_black":
            raise ResumeError("Repair batch replayed the first game or used the wrong Candidate color")
        repair_manifest = _batch_commit(
            state, repair_dir, repair_id, run_id, repair_parsed
        )
        _record_batch_event(state, chain, state_path, repair_id, repair_manifest)
        after = aggregate_pairs(state)
        if after["completed_pairs"] != 1 or after["games"] != 2:
            raise ResumeError("Repaired pair was not committed exactly once")
        if state["pairs"]["1"]["games"]["candidate_white"] != first_leg_before:
            raise ResumeError("First game evidence changed during second-leg repair")
        if set(state["pairs"]["1"]["games"]) != {"candidate_white", "candidate_black"}:
            raise ResumeError("Repaired pair does not contain both Candidate colors")

        comparison_keys = (
            "completed_pairs", "games", "candidate_game_wdl", "candidate_color_wdl",
            "pentanomial_counts", "decision", "finish_reason", "stopping_pair",
        )
        mismatches = {
            key: {"continuous": reference_summary[key], "segmented": after[key]}
            for key in comparison_keys if reference_summary[key] != after[key]
        }
        if reference_summary["log_likelihood_hex"] != after["log_likelihood_hex"]:
            mismatches["log_likelihood_hex"] = {
                "continuous": reference_summary["log_likelihood_hex"],
                "segmented": after["log_likelihood_hex"],
            }
        if mismatches:
            raise ResumeError(f"Continuous/segmented Fastchess statistics differ: {mismatches}")

        rebuilt_stats = make_fastchess_stats_config(actual_config, state)["stats"][candidate_stats]
        if _stats_projection(rebuilt_stats) != expected_reference_stats:
            raise ResumeError("Final segmented Fastchess Candidate Stats differ from the continuous reference config")
        final_summary = {
            "producer_run_id": producer_report["producer_run_id"],
            "consumer_run_id": str(run_id),
            "experiment_id": state["experiment_id"],
            "first_game_not_replayed": True,
            "first_game_evidence_unchanged": True,
            "second_game_only": True,
            "repair_started_games": repair_parsed["started_games"],
            "repair_finished_games": repair_parsed["finished_games"],
            "repair_pair_id": actual_pair_id,
        "repair_candidate_color": repair_parsed["legs"][0]["candidate_color"],
            "pre_repair_completed_pairs": 0,
            "post_repair_completed_pairs": after["completed_pairs"],
            "pre_repair_pentanomial_counts": aggregate_pairs(original_state)["pentanomial_counts"],
            "continuous_summary": reference_summary,
            "segmented_summary": after,
            "continuous_fastchess_config_stats": expected_reference_stats,
            "reconstructed_fastchess_config_stats": _stats_projection(rebuilt_stats),
            "reference_manifest_sha256": hash_manifest(reference_manifest),
            "partial_manifest_sha256": next(
                item["manifest_sha256"] for item in state["batches"]
                if item["batch_id"] == "batch-partial-0001"
            ),
            "repair_manifest_sha256": hash_manifest(repair_manifest),
            "protocol": PROTOCOL,
        }
        _json_write(output_root / "final-state.json", state)
        _json_write(output_root / "integration-report.json", final_summary)
        verify_event_chain(chain, state)
        write_artifact_manifest(output_root)
    finally:
        bench.remove_engine_worktrees(worktrees)
        shutil.rmtree(worktree_root, ignore_errors=True)


def negative_artifact_checks(root: Path) -> dict[str, bool]:
    root = Path(root)
    checks = {}
    state_path = root / "state.json"
    raw = json.loads(state_path.read_text(encoding="utf-8"))
    wrong_identity = copy.deepcopy(raw["identity"])
    wrong_identity["candidate_sha"] = "f" * 40
    try:
        load_state(state_path, wrong_identity)
    except ResumeError:
        checks["wrong_candidate_sha_rejected"] = True
    else:
        raise ResumeError("Mismatched Candidate SHA was not rejected")
    wrong_mode = copy.deepcopy(raw["identity"])
    wrong_mode["mode"] = "fixed_time"
    try:
        load_state(state_path, wrong_mode)
    except ResumeError:
        checks["wrong_experiment_identity_rejected"] = True
    else:
        raise ResumeError("Mismatched experiment identity was not rejected")

    with tempfile.TemporaryDirectory(prefix="search61-tamper-check-") as temp:
        copied = Path(temp) / "partial"
        shutil.copytree(root / "batches" / "batch-partial-0001", copied)
        with (copied / "games.pgn").open("ab") as stream:
            stream.write(b"\n% tampered evidence\n")
        try:
            verify_batch_manifest(copied)
        except ResumeError:
            checks["tampered_batch_file_rejected"] = True
        else:
            raise ResumeError("Tampered batch evidence was not rejected")
    return checks


def plan_next_batch(state: dict[str, Any], batch_pairs: int = 20) -> dict[str, int] | None:
    """Choose the next cumulative Fastchess round window from the durable pair ledger."""
    if isinstance(batch_pairs, bool) or not isinstance(batch_pairs, int) or not 1 <= batch_pairs <= 640:
        raise ResumeError("Batch size must be an integer in [1, 640]")
    summary = aggregate_pairs(state)
    for key, pair in state["pairs"].items():
        if pair.get("status") in ("partial", "ambiguous"):
            raise ResumeError(f"Pair {key} must be repaired or quarantined before scheduling a new batch")
    if summary["decision"] != "inconclusive" or summary["completed_pairs"] >= 640:
        return None
    start_pair = summary["completed_pairs"] + 1
    end_pair = min(640, start_pair + batch_pairs - 1)
    return {
        "start_pair": start_pair,
        "end_pair": end_pair,
        # Fastchess -config starts its scheduler at initial_matchcount/games + 1.
        # rounds is the cumulative ending round, not this batch's delta.
        "fastchess_rounds": end_pair,
        "new_pairs": end_pair - start_pair + 1,
        "expected_new_games": 2 * (end_pair - start_pair + 1),
    }


def repair_partial_pair(
    *,
    binary: Path, state: dict[str, Any], state_path: Path, chain: Path,
    root: Path, opening_lines: list[str], baseline_dir: Path, candidate_dir: Path,
    run_id: str, pair_id: int | None = None,
) -> dict[str, Any]:
    """Run only the missing color leg for the final partial pair; never replay its saved leg."""
    partial = [
        (int(key), pair) for key, pair in state["pairs"].items()
        if pair.get("status") == "partial"
    ]
    ambiguous = [
        key for key, pair in state["pairs"].items()
        if pair.get("status") == "ambiguous"
    ]
    if ambiguous:
        raise ResumeError(f"Quarantined pairs block repair: {ambiguous}")
    if len(partial) != 1:
        raise ResumeError("Repair requires exactly one incomplete pair")
    actual_pair_id, pair = partial[0]
    if pair_id is not None and pair_id != actual_pair_id:
        raise ResumeError("Requested repair pair differs from the durable partial pair")
    missing_colors = set(("candidate_white", "candidate_black")) - set(pair["games"])
    if len(missing_colors) != 1:
        raise ResumeError("Partial pair does not have exactly one missing color")
    missing_color = next(iter(missing_colors))
    if len(opening_lines) != 640:
        raise ResumeError("Repair opening suite must contain the pinned 640 positions")
    order_lines = fastchess_opening_order(opening_lines, OPENING_SEED)
    repair_opening = Path(root) / f"repair-pair-{actual_pair_id:04d}.epd"
    repair_opening.parent.mkdir(parents=True, exist_ok=True)
    repair_opening.write_text(order_lines[actual_pair_id - 1] + "\n", encoding="utf-8")
    batch_id = f"batch-repair-{actual_pair_id:04d}-{len(state['batches']) + 1:04d}"
    batch_dir = Path(root) / "batches" / batch_id
    process_state = new_state(state["identity"])
    process_result, parsed = _make_batch(
        binary=binary, state=process_state, batch_dir=batch_dir,
        batch_id=batch_id, baseline_dir=baseline_dir, candidate_dir=candidate_dir,
        opening_file=repair_opening, rounds=1, games=1,
        reverse=(missing_color == "candidate_black"),
        sprt_enabled=False, random_openings=False,
        pair_override=actual_pair_id, expected_candidate_color=missing_color,
    )
    if process_result["returncode"] != 0 or parsed["started_games"] != 1 or parsed["finished_games"] != 1:
        raise ResumeError("Repair did not finish exactly one missing color game")
    if len(parsed["legs"]) != 1 or parsed["legs"][0]["candidate_color"] != missing_color:
        raise ResumeError("Repair batch contains a game outside the missing color leg")
    manifest = _batch_commit(state, batch_dir, batch_id, run_id, parsed)
    _record_batch_event(state, chain, state_path, batch_id, manifest)
    summary = aggregate_pairs(state)
    if summary["completed_pairs"] != state["completed_pairs"]:
        raise ResumeError("Repair changed the pair count inconsistently")
    return {"batch_id": batch_id, "manifest": manifest, "summary": summary}


def run_next_fastchess_batch(
    *,
    binary: Path, state: dict[str, Any], state_path: Path, chain: Path,
    root: Path, openings_file: Path, baseline_dir: Path, candidate_dir: Path,
    run_id: str, batch_pairs: int = 20,
) -> dict[str, Any] | None:
    """Run the next bounded batch from saved config stats and the exact opening offset."""
    plan = plan_next_batch(state, batch_pairs)
    if plan is None:
        return None
    batch_id = f"batch-{plan['start_pair']:04d}-{plan['end_pair']:04d}"
    batch_dir = Path(root) / "batches" / batch_id
    process_result, parsed = _make_batch(
        binary=binary, state=state, batch_dir=batch_dir,
        batch_id=batch_id, baseline_dir=baseline_dir, candidate_dir=candidate_dir,
        opening_file=openings_file, rounds=plan["fastchess_rounds"], games=2,
        allow_nonzero=True,
    )
    returned_pairs = sorted({leg["pair_id"] for leg in parsed["legs"]})
    expected_pairs = list(range(plan["start_pair"], plan["end_pair"] + 1))
    if process_result["returncode"] == 0:
        if returned_pairs != expected_pairs or parsed["finished_games"] != plan["expected_new_games"]:
            raise ResumeError("Fastchess normal exit did not produce the exact planned new pair window")
    elif not parsed["legs"] and not parsed["attempts"]:
        raise ResumeError("Interrupted batch contains no completed or attempted game evidence")
    manifest = _batch_commit(state, batch_dir, batch_id, run_id, parsed)
    _record_batch_event(state, chain, state_path, batch_id, manifest)
    summary = aggregate_pairs(state)
    return {
        "plan": plan,
        "batch_id": batch_id,
        "manifest": manifest,
        "process": process_result,
        "summary": summary,
        "interrupted": process_result["returncode"] != 0,
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    producer = sub.add_parser("produce")
    producer.add_argument("--fastchess", type=Path, required=True)
    producer.add_argument("--output-root", type=Path, required=True)
    producer.add_argument("--harness-sha", required=True)
    producer.add_argument("--run-id", required=True)
    consumer = sub.add_parser("consume")
    consumer.add_argument("--fastchess", type=Path, required=True)
    consumer.add_argument("--artifact-root", type=Path, required=True)
    consumer.add_argument("--output-root", type=Path, required=True)
    consumer.add_argument("--run-id", required=True)
    negative = sub.add_parser("negative-checks")
    negative.add_argument("--artifact-root", type=Path, required=True)
    return parser


def main() -> int:
    args = _parser().parse_args()
    try:
        if args.action == "produce":
            produce_cross_run_artifact(
                binary=args.fastchess.resolve(), output_root=args.output_root,
                harness_sha=args.harness_sha, run_id=args.run_id,
            )
        elif args.action == "consume":
            consume_cross_run_artifact(
                binary=args.fastchess.resolve(), artifact_root=args.artifact_root,
                output_root=args.output_root, run_id=args.run_id,
            )
        elif args.action == "negative-checks":
            result = negative_artifact_checks(args.artifact_root)
            print(json.dumps(result, sort_keys=True, indent=2))
        return 0
    except (OSError, subprocess.CalledProcessError, ResumeError, ValueError) as exc:
        print(f"SEARCH-61 resumability failure: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
