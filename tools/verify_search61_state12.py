#!/usr/bin/env python3
"""Independent offline verifier for a 12-pair / 24-game SEARCH-61 state.

This tool deliberately does not import the resume runner, its recovery code, or its
state validators. It checks the artifact inventory, batch manifests, state checksum,
pair/game ledgers, event-chain hashes, PGN/NDJSON agreement, pinned opening order,
resource-mode configuration, and externally supplied provenance metadata.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import chess

from tools.search61_resource_policy import ResourcePolicyError, validate_fastchess_config

SCHEMA_VERSION = 1
PAIR_COUNT = 12
GAME_COUNT = 24
REQUIRED_FILES = (
    "games.pgn", "events.ndjson", "fastchess.log", "stdout.txt", "stderr.txt",
    "config.input.json", "config.output.json", "command.json", "validation.json",
)
ZERO_HASH = "0" * 64
RESULTS = {"1-0", "0-1", "1/2-1/2"}


class VerificationError(ValueError):
    pass


def canonical_json(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git_blob_sha1_bytes(value: bytes) -> str:
    """Return Git's object SHA-1 for a blob, including its canonical header."""
    if not isinstance(value, bytes):
        raise TypeError("Git blob input must be bytes")
    header = f"blob {len(value)}".encode("ascii") + b"\0"
    return hashlib.sha1(header + value).hexdigest()


def _verify_file_record(path: Path, record: Any, label: str) -> None:
    if not isinstance(record, dict):
        raise VerificationError(f"{label}: malformed Manifest file record")
    payload = path.read_bytes()
    if len(payload) != record.get("size"):
        raise VerificationError(f"{label}: file size mismatch")
    if sha256_bytes(payload) != record.get("sha256"):
        raise VerificationError(f"{label}: SHA256 mismatch")
    if "git_blob_sha1" in record:
        _hex(record["git_blob_sha1"], 40, f"{label}.git_blob_sha1")
        actual = git_blob_sha1_bytes(payload)
        if actual != record["git_blob_sha1"]:
            raise VerificationError(
                f"{label}: Git blob SHA-1 mismatch: {actual} != {record['git_blob_sha1']}"
            )


def _hex(value: Any, length: int, label: str) -> None:
    if (
        not isinstance(value, str) or len(value) != length
        or any(char not in "0123456789abcdef" for char in value)
    ):
        raise VerificationError(f"{label} must be {length} lowercase hexadecimal characters")


def _fastchess_opening_order(items: list[str], seed: int) -> list[str]:
    """Independent reproduction of Fastchess v1.8.3-alpha mt19937_64 shuffle."""
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= (1 << 64) - 1:
        raise VerificationError("opening_seed is not an unsigned 64-bit integer")
    mt = [0] * 312
    mt[0] = seed
    mask = (1 << 64) - 1
    for index in range(1, 312):
        previous = mt[index - 1]
        mt[index] = (6364136223846793005 * (previous ^ (previous >> 62)) + index) & mask
    cursor = 312

    def next_uint64() -> int:
        nonlocal cursor
        if cursor >= 312:
            for index in range(312):
                value = (mt[index] & 0xFFFFFFFF80000000) + (mt[(index + 1) % 312] & 0x7FFFFFFF)
                twisted = value >> 1
                if value & 1:
                    twisted ^= 0xB5026F5AA96619E9
                mt[index] = mt[(index + 156) % 312] ^ twisted
            cursor = 0
        value = mt[cursor]
        cursor += 1
        value ^= (value >> 29) & 0x5555555555555555
        value ^= (value << 17) & 0x71D67FFFEDA60000
        value ^= (value << 37) & 0xFFF7EEE000000000
        value ^= value >> 43
        return value & mask

    ordered = list(items)
    for index in range(max(0, len(ordered) - 1)):
        selected = index + next_uint64() % (len(ordered) - index)
        ordered[index], ordered[selected] = ordered[selected], ordered[index]
    return ordered


def _parse_position(value: str) -> chess.Board:
    fields = value.strip().split()
    if len(fields) not in (4, 6):
        raise VerificationError("Position must contain four EPD fields or six FEN fields")
    try:
        if len(fields) == 4:
            board, _operations = chess.Board.from_epd(" ".join(fields))
        else:
            board = chess.Board(" ".join(fields))
    except (ValueError, IndexError) as exc:
        raise VerificationError(f"Invalid EPD/FEN position: {exc}") from exc
    if not board.is_valid():
        raise VerificationError("Position is not a valid chess position")
    return board


def _canonical_epd(value: str) -> str:
    """Semantic opening identity: board, turn, castling and legally available EP."""
    return " ".join(_parse_position(value).fen(en_passant="legal").split()[:4])


def _canonical_fen_state(value: str) -> str:
    """Complete six-field FEN identity, retaining both move counters."""
    if len(value.strip().split()) != 6:
        raise VerificationError("Full FEN-state comparison requires all six fields")
    result = _parse_position(value).fen(en_passant="legal")
    if len(result.split()) != 6:
        raise VerificationError("Canonical full FEN did not retain six fields")
    return result


def _load_json(path: Path, label: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise VerificationError(f"Cannot read {label}: {exc}") from exc


def _verify_inventory(root: Path, manifest_name: str) -> dict[str, Any]:
    manifest_path = root / manifest_name
    manifest = _load_json(manifest_path, "root artifact manifest")
    if not isinstance(manifest, dict) or manifest.get("schema_version") != 1:
        raise VerificationError("Root artifact manifest schema is invalid")
    files = manifest.get("files")
    if not isinstance(files, dict):
        raise VerificationError("Root artifact manifest has no file table")
    actual: dict[str, Path] = {}
    for path in root.rglob("*"):
        if path.is_symlink():
            raise VerificationError(f"Artifact contains a symbolic link: {path.relative_to(root)}")
        if path.is_dir():
            continue
        if not path.is_file():
            raise VerificationError(f"Artifact contains a non-regular entry: {path.relative_to(root)}")
        relative = path.relative_to(root).as_posix()
        if relative != manifest_name:
            actual[relative] = path
    if set(actual) != set(files):
        missing = sorted(set(files) - set(actual))
        extra = sorted(set(actual) - set(files))
        raise VerificationError(f"Root manifest inventory mismatch: missing={missing}, extra={extra}")
    for name, record in files.items():
        if not isinstance(record, dict):
            raise VerificationError(f"Invalid root manifest record for {name}")
        path = actual[name]
        _verify_file_record(path, record, f"Root artifact {name}")
    if manifest.get("file_count") != len(files):
        raise VerificationError("Root manifest file_count differs from its file table")
    return manifest


def _verify_batch_directory(path: Path, experiment_id: str, expected_batch_id: str) -> dict[str, Any]:
    manifest = _load_json(path / "manifest.json", f"{expected_batch_id} batch manifest")
    if not isinstance(manifest, dict) or manifest.get("schema_version") != SCHEMA_VERSION:
        raise VerificationError(f"{expected_batch_id}: batch manifest schema is invalid")
    if manifest.get("experiment_id") != experiment_id or manifest.get("batch_id") != expected_batch_id:
        raise VerificationError(f"{expected_batch_id}: experiment/batch identity mismatch")
    files = manifest.get("files")
    if not isinstance(files, dict) or set(files) != set(REQUIRED_FILES):
        raise VerificationError(f"{expected_batch_id}: manifest does not cover the exact required file set")
    if manifest.get("required_files") != list(REQUIRED_FILES):
        raise VerificationError(f"{expected_batch_id}: required_files contract differs")
    for name, record in files.items():
        file_path = path / name
        if file_path.is_symlink() or not file_path.is_file():
            raise VerificationError(f"{expected_batch_id}: missing or unsafe evidence file {name}")
        _verify_file_record(file_path, record, f"{expected_batch_id}/{name}")
    actual = {item.name for item in path.iterdir() if item.name != "manifest.json"}
    if actual != set(REQUIRED_FILES):
        raise VerificationError(
            f"{expected_batch_id}: file inventory mismatch: "
            f"missing={sorted(set(REQUIRED_FILES)-actual)}, extra={sorted(actual-set(REQUIRED_FILES))}"
        )
    if manifest.get("missing_files") != [] or manifest.get("unexpected_files") != []:
        raise VerificationError(f"{expected_batch_id}: manifest records missing or unexpected files")
    if manifest.get("complete") is not True:
        raise VerificationError(f"{expected_batch_id}: batch manifest is not complete")
    return manifest


def _parse_pgn(path: Path, starts: dict[int, dict[str, Any]]) -> dict[int, dict[str, Any]]:
    content = path.read_text(encoding="utf-8")
    blocks = [
        item for item in re.split(r"(?m)(?=^\[Event\s)", content)
        if item.strip()
    ]
    games: dict[int, dict[str, Any]] = {}
    for block_number, block in enumerate(blocks, 1):
        header_text, separator, body = block.partition("\n\n")
        if not separator:
            raise VerificationError(f"PGN block {block_number} has no header/body separator")
        tags: dict[str, str] = {}
        for line in header_text.splitlines():
            match = re.fullmatch(r'\[([A-Za-z0-9_]+)\s+"(.*)"\]', line.strip())
            if match:
                key, value = match.groups()
                if key in tags:
                    raise VerificationError(f"PGN block {block_number} duplicates tag {key}")
                tags[key] = value
        try:
            game_id = int(tags["GameId"])
        except (KeyError, ValueError) as exc:
            raise VerificationError(f"PGN block {block_number} lacks a numeric GameId") from exc
        if game_id <= 0 or game_id in games:
            raise VerificationError(f"PGN has a duplicate/invalid GameId {game_id}")
        result = tags.get("Result")
        if result not in RESULTS:
            raise VerificationError(f"PGN GameId {game_id} has an invalid Result tag")
        start = starts.get(game_id)
        fen = tags.get("FEN") or (start or {}).get("start_fen")
        if not isinstance(fen, str):
            raise VerificationError(f"PGN GameId {game_id} has no FEN/start position")
        try:
            board = chess.Board(fen)
        except ValueError as exc:
            raise VerificationError(f"PGN GameId {game_id} has an invalid FEN: {exc}") from exc
        if not board.is_valid():
            raise VerificationError(f"PGN GameId {game_id} starts from an invalid position")

        cleaned = re.sub(r"\{.*?\}", " ", body, flags=re.DOTALL)
        cleaned = re.sub(r";[^\n]*", " ", cleaned)
        tokens = cleaned.split()
        moves: list[str] = []
        movetext_result = None
        for token in tokens:
            if re.fullmatch(r"\d+\.(?:\.\.)?", token) or token.startswith("$"):
                continue
            if token in RESULTS or token == "*":
                movetext_result = token
                continue
            try:
                move = chess.Move.from_uci(token)
                if not board.is_legal(move):
                    raise ValueError("illegal UCI move")
            except ValueError:
                try:
                    move = board.parse_san(token)
                except ValueError as exc:
                    raise VerificationError(
                        f"PGN GameId {game_id} has an invalid move token {token!r}"
                    ) from exc
            board.push(move)
            moves.append(move.uci())
        if movetext_result != result:
            raise VerificationError(f"PGN GameId {game_id} movetext result differs from Result tag")
        games[game_id] = {
            "headers": tags, "result": result, "moves": moves,
            "final_fen": board.fen(en_passant="legal"),
        }
    return games


def _verify_event_chain(path: Path, state: dict[str, Any]) -> list[dict[str, Any]]:
    raw = path.read_bytes()
    if raw and not raw.endswith(b"\n"):
        raise VerificationError("Event-chain final NDJSON record is truncated")
    entries = []
    previous = ZERO_HASH
    for sequence, line in enumerate(raw.splitlines(), 1):
        try:
            record = json.loads(line)
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise VerificationError(f"Malformed event-chain record {sequence}: {exc}") from exc
        if not isinstance(record, dict) or set(record) != {
            "sequence", "previous_sha256", "event", "sha256"
        }:
            raise VerificationError(f"Invalid event-chain record shape at sequence {sequence}")
        body = {
            "sequence": record["sequence"],
            "previous_sha256": record["previous_sha256"],
            "event": record["event"],
        }
        digest = sha256_bytes(canonical_json(body))
        if (
            record["sequence"] != sequence
            or record["previous_sha256"] != previous
            or record["sha256"] != digest
        ):
            raise VerificationError(f"Event-chain hash/link mismatch at sequence {sequence}")
        previous = digest
        entries.append(record)
    tip = entries[-1]["sha256"] if entries else ZERO_HASH
    if state.get("event_chain_count") != len(entries) or state.get("event_chain_tip") != tip:
        raise VerificationError("State event-chain count/tip differs from the journal")
    return entries


def _candidate_result(white_result: str, candidate_color: str) -> str:
    if white_result == "1/2-1/2":
        return "D"
    if candidate_color == "candidate_white":
        return "W" if white_result == "1-0" else "L"
    return "L" if white_result == "1-0" else "W"


def identity_opening_hash(state: dict[str, Any], pair_id: int) -> str:
    order = state.get("identity", {}).get("opening_order")
    if not isinstance(order, list) or len(order) < pair_id:
        raise VerificationError(f"State identity lacks opening hash for pair {pair_id}")
    return order[pair_id - 1]


def _rebuild_committed_pair_ledger(
    root: Path,
    state: dict[str, Any],
    batch_by_id: dict[str, dict[str, Any]],
    batch_manifest_by_id: dict[str, dict[str, Any]],
    ordered_opening_lines: list[str] | None,
) -> dict[str, Any]:
    """Rebuild pair/game/attempt ledgers from committed raw batch evidence."""
    if ordered_opening_lines is None or len(ordered_opening_lines) != 640:
        raise VerificationError("Cannot rebuild pair ledger without the verified 640-opening order")

    entries = _verify_event_chain(root / "events.chain.ndjson", state)
    commits: list[tuple[str, str, int]] = []
    committed_ids: set[str] = set()
    checkpoint_created = False
    checkpoint_manifested = False
    artifact_restored = False

    for record in entries:
        event = record.get("event")
        if not isinstance(event, dict):
            raise VerificationError("Event-chain event payload is not an object")
        kind = event.get("kind")
        if kind == "checkpoint_created":
            if checkpoint_created or commits:
                raise VerificationError("Illegal transition: duplicate/late checkpoint_created")
            checkpoint_created = True
        elif kind == "batch_manifested":
            if not checkpoint_created or artifact_restored or event.get("manifest_complete") is not True:
                raise VerificationError("Illegal transition: batch_manifested lacks a verified checkpoint/manifest")
            checkpoint_manifested = True
        elif kind == "artifact_restored":
            if not checkpoint_created or not checkpoint_manifested or artifact_restored:
                raise VerificationError("Illegal transition: artifact_restored without one prepared checkpoint")
            artifact_restored = True
        elif kind == "batch_committed":
            batch_id = event.get("batch_id")
            digest = event.get("manifest_sha256")
            completed_pairs = event.get("completed_pairs")
            if not isinstance(batch_id, str) or batch_id not in batch_by_id:
                raise VerificationError(f"batch_committed references unknown batch {batch_id!r}")
            if batch_id in committed_ids:
                raise VerificationError(f"Duplicate batch_committed event for {batch_id}")
            if digest != batch_by_id[batch_id].get("manifest_sha256"):
                raise VerificationError(f"batch_committed Manifest SHA differs for {batch_id}")
            if isinstance(completed_pairs, bool) or not isinstance(completed_pairs, int):
                raise VerificationError(f"batch_committed has invalid completed_pairs for {batch_id}")
            committed_ids.add(batch_id)
            commits.append((batch_id, digest, completed_pairs))
        else:
            raise VerificationError(f"Unknown event-chain transition: {kind!r}")

    if committed_ids != set(batch_by_id):
        raise VerificationError(
            "Committed batch set differs from state batch ledger: "
            f"uncommitted={sorted(set(batch_by_id)-committed_ids)}, "
            f"unregistered={sorted(committed_ids-set(batch_by_id))}"
        )
    state_batch_order = [
        (item.get("batch_id"), item.get("manifest_sha256")) for item in state.get("batches", [])
    ]
    if state_batch_order != [(batch_id, digest) for batch_id, digest, _ in commits]:
        raise VerificationError("State batch order/Manifest references differ from event-chain commit order")

    batches_root = root / "batches"
    batch_dirs = {p.name for p in batches_root.iterdir() if p.is_dir()} if batches_root.is_dir() else set()
    if batch_dirs != set(batch_by_id):
        raise VerificationError(
            f"Batch directory inventory mismatch: missing={sorted(set(batch_by_id)-batch_dirs)}, "
            f"extra={sorted(batch_dirs-set(batch_by_id))}"
        )

    rebuilt: dict[str, dict[str, Any]] = {}
    totals = {"started_games": 0, "finished_games": 0, "aborted_games": 0, "attempts": 0}

    for batch_id, manifest_sha, committed_count in commits:
        batch_dir = batches_root / batch_id
        manifest = batch_manifest_by_id[batch_id]
        files = manifest["files"]
        evidence = {
            "pgn_sha256": files["games.pgn"]["sha256"],
            "events_sha256": files["events.ndjson"]["sha256"],
            "manifest_sha256": manifest_sha,
        }
        raw = (batch_dir / "events.ndjson").read_bytes()
        if raw and not raw.endswith(b"\n"):
            raise VerificationError(f"{batch_id}: NDJSON final record is truncated")
        events = []
        for line_no, line in enumerate(raw.splitlines(), 1):
            try:
                item = json.loads(line)
            except (UnicodeError, json.JSONDecodeError) as exc:
                raise VerificationError(f"{batch_id}: malformed NDJSON line {line_no}: {exc}") from exc
            if not isinstance(item, dict) or not isinstance(item.get("event"), str):
                raise VerificationError(f"{batch_id}: invalid NDJSON event at line {line_no}")
            events.append(item)

        starts: dict[int, dict[str, Any]] = {}
        finishes: dict[int, dict[str, Any]] = {}
        aborted: dict[int, dict[str, Any]] = {}
        for item in events:
            event_name = item["event"]
            if event_name not in {"game_started", "game_finished", "game_aborted"}:
                continue
            gid = item.get("game")
            target = starts if event_name == "game_started" else finishes if event_name == "game_finished" else aborted
            if isinstance(gid, bool) or not isinstance(gid, int) or gid <= 0 or gid in target:
                raise VerificationError(f"{batch_id}: duplicate/invalid {event_name} ID {gid!r}")
            target[gid] = item
        if not set(finishes).issubset(starts):
            raise VerificationError(f"{batch_id}: game_finished without game_started")
        if not set(aborted).issubset(starts) or set(aborted).intersection(finishes):
            raise VerificationError(f"{batch_id}: game_aborted is unstarted or also finished")
        pgn_games = _parse_pgn(batch_dir / "games.pgn", starts)
        if set(pgn_games) != set(finishes):
            raise VerificationError(f"{batch_id}: PGN GameId set differs from game_finished set")

        projected_legs: list[dict[str, Any]] = []
        projected_attempts: list[dict[str, Any]] = []
        for gid in sorted(finishes):
            start, finish, pgn = starts[gid], finishes[gid], pgn_games[gid]
            players = (start.get("white"), start.get("black"))
            if players == ("PyChess-candidate", "PyChess-baseline"):
                color = "candidate_white"
            elif players == ("PyChess-baseline", "PyChess-candidate"):
                color = "candidate_black"
            else:
                raise VerificationError(f"{batch_id}: game {gid} has unexpected engine/color mapping")
            pair_id = start.get("round")
            if isinstance(pair_id, bool) or not isinstance(pair_id, int) or not 1 <= pair_id <= PAIR_COUNT:
                raise VerificationError(f"{batch_id}: game {gid} has invalid State-12 pair ID {pair_id!r}")
            start_fen = start.get("start_fen")
            expected_opening = ordered_opening_lines[pair_id - 1]
            if not isinstance(start_fen, str) or _canonical_epd(start_fen) != _canonical_epd(expected_opening):
                raise VerificationError(f"{batch_id}: game {gid} opening differs from pinned pair {pair_id}")
            if (pgn["headers"].get("White"), pgn["headers"].get("Black")) != players:
                raise VerificationError(f"{batch_id}: PGN colors differ from NDJSON for game {gid}")
            if pgn["headers"].get("FEN") and _canonical_fen_state(pgn["headers"]["FEN"]) != _canonical_fen_state(start_fen):
                raise VerificationError(f"{batch_id}: PGN FEN differs from NDJSON for game {gid}")
            if pgn["headers"].get("GameId") != str(gid) or pgn["headers"].get("Result") != finish.get("result"):
                raise VerificationError(f"{batch_id}: PGN GameId/result differs for game {gid}")
            if pgn["result"] != finish.get("result"):
                raise VerificationError(f"{batch_id}: PGN movetext result differs for game {gid}")

            candidate_result = _candidate_result(finish["result"], color)
            canonical_id = 2 * pair_id - 1 if color == "candidate_white" else 2 * pair_id
            pair_key = str(pair_id)
            pair = rebuilt.setdefault(pair_key, {
                "pair_id": pair_id, "opening_sha256": identity_opening_hash(state, pair_id),
                "games": {}, "status": "partial", "attempts": [],
            })
            if color in pair["games"]:
                raise VerificationError(f"Pair {pair_id}/{color} is committed more than once")
            pair["games"][color] = {
                "status": "complete", "game_id": canonical_id, "fastchess_game_id": gid,
                "batch_id": batch_id, "result": candidate_result, "evidence": evidence,
            }
            projected_legs.append({
                "pair_id": pair_id, "candidate_color": color,
                "candidate_result": candidate_result, "canonical_game_id": canonical_id,
                "fastchess_game_id": gid, "opening_sha256": pair["opening_sha256"],
            })

        for gid in sorted(set(starts) - set(finishes)):
            start = starts[gid]
            color = (
                "candidate_white" if start.get("white") == "PyChess-candidate"
                else "candidate_black" if start.get("black") == "PyChess-candidate"
                else None
            )
            pair_id = start.get("round")
            start_fen = start.get("start_fen")
            if color is None or isinstance(pair_id, bool) or not isinstance(pair_id, int) or not 1 <= pair_id <= PAIR_COUNT:
                raise VerificationError(f"{batch_id}: unfinished game {gid} has invalid pair/color")
            if not isinstance(start_fen, str) or _canonical_epd(start_fen) != _canonical_epd(ordered_opening_lines[pair_id - 1]):
                raise VerificationError(f"{batch_id}: unfinished game {gid} opening differs from pinned pair")
            pair_key = str(pair_id)
            pair = rebuilt.setdefault(pair_key, {
                "pair_id": pair_id, "opening_sha256": identity_opening_hash(state, pair_id),
                "games": {}, "status": "partial", "attempts": [],
            })
            attempt = {
                "batch_id": batch_id, "color": color,
                "status": "aborted" if gid in aborted else "not_finished",
                "fastchess_game_id": gid, "reason": aborted.get(gid, {}).get("reason"),
            }
            pair["attempts"].append(attempt)
            projected_attempts.append({
                "pair_id": pair_id, "candidate_color": color, "status": attempt["status"],
                "fastchess_game_id": gid, "reason": attempt["reason"],
                "opening_sha256": pair["opening_sha256"],
            })

        for pair in rebuilt.values():
            pair["status"] = "complete" if set(pair["games"]) == {"candidate_white", "candidate_black"} else "partial"

        validation = _load_json(batch_dir / "validation.json", f"{batch_id} validation")
        if validation.get("legs") != projected_legs:
            raise VerificationError(f"{batch_id}: validation.json legs differ from PGN/NDJSON replay")
        if validation.get("attempts", []) != projected_attempts:
            raise VerificationError(f"{batch_id}: validation.json attempts differ from NDJSON replay")
        for field, actual in (
            ("started_games", len(starts)), ("finished_games", len(finishes)),
            ("aborted_games", len(aborted)),
        ):
            if field in validation and validation[field] != actual:
                raise VerificationError(f"{batch_id}: validation.json {field} differs from raw events")

        totals["started_games"] += len(starts)
        totals["finished_games"] += len(finishes)
        totals["aborted_games"] += len(aborted)
        totals["attempts"] += len(projected_attempts)
        completed_so_far = sum(pair["status"] == "complete" for pair in rebuilt.values())
        if completed_so_far != committed_count:
            raise VerificationError(
                f"{batch_id}: batch_committed completed_pairs={committed_count}, replayed={completed_so_far}"
            )

    if set(rebuilt) != {str(i) for i in range(1, PAIR_COUNT + 1)}:
        raise VerificationError(f"Replayed pair IDs differ from 1..12: observed={sorted(rebuilt, key=int)}")
    if any(pair["status"] != "complete" for pair in rebuilt.values()):
        raise VerificationError("Replayed State-12 contains an incomplete pair")
    if sum(len(pair["games"]) for pair in rebuilt.values()) != GAME_COUNT:
        raise VerificationError("Replayed State-12 does not contain exactly 24 games")

    stored_pairs = state.get("pairs")
    stored_keys = set(stored_pairs) if isinstance(stored_pairs, dict) else set()
    differences = {}
    for pair_id in sorted(set(rebuilt) | stored_keys):
        actual = stored_pairs.get(pair_id) if isinstance(stored_pairs, dict) else None
        if rebuilt.get(pair_id) != actual:
            differences[pair_id] = {"replayed": rebuilt.get(pair_id), "state": actual}
    if differences:
        raise VerificationError(
            "state.json pair ledger differs from replayed committed evidence: "
            + json.dumps(differences, ensure_ascii=False, sort_keys=True)
        )

    mapping = {
        ("W", "W"): "WW", ("W", "D"): "WD", ("D", "W"): "WD",
        ("W", "L"): "WL_DD", ("L", "W"): "WL_DD", ("D", "D"): "WL_DD",
        ("L", "D"): "LD", ("D", "L"): "LD", ("L", "L"): "LL",
    }
    penta = {name: 0 for name in ("LL", "LD", "WL_DD", "WD", "WW")}
    wdl = {"wins": 0, "draws": 0, "losses": 0}
    color_wdl = {
        "white": {"wins": 0, "draws": 0, "losses": 0},
        "black": {"wins": 0, "draws": 0, "losses": 0},
    }
    for pair_id in range(1, PAIR_COUNT + 1):
        pair = rebuilt[str(pair_id)]
        outcomes = (pair["games"]["candidate_white"]["result"], pair["games"]["candidate_black"]["result"])
        penta[mapping[outcomes]] += 1
        for color, outcome in zip(("white", "black"), outcomes):
            category = {"W": "wins", "D": "draws", "L": "losses"}[outcome]
            wdl[category] += 1
            color_wdl[color][category] += 1
    return {
        "statistics": {
            "completed_pairs": PAIR_COUNT, "games": GAME_COUNT,
            "candidate_game_wdl": wdl, "candidate_color_wdl": color_wdl,
            "pentanomial_counts": penta,
        },
        "evidence_totals": {**totals, "committed_batches": len(commits)},
    }


def _resource_config_check(path: Path, mode: str) -> None:
    config = _load_json(path, path.name)
    try:
        validate_fastchess_config(config, mode)
    except ResourcePolicyError as exc:
        raise VerificationError(f"{path.name}: {exc}") from exc
    engines = config.get("engines") if isinstance(config, dict) else None
    if not isinstance(engines, list) or len(engines) != 2:
        raise VerificationError(f"{path.name}: expected two engine configurations")
    names = {item.get("name") for item in engines if isinstance(item, dict)}
    if names != {"PyChess-candidate", "PyChess-baseline"}:
        raise VerificationError(f"{path.name}: Candidate/Baseline engine names differ")
    for engine in engines:
        limit = engine.get("limit")
        options = engine.get("options")
        option_map = {
            str(item[0]): str(item[1]) for item in options
            if isinstance(item, list) and len(item) == 2
        } if isinstance(options, list) else {}
        if option_map != {"Hash": "32", "OwnBook": "false", "Threads": "1"}:
            raise VerificationError(f"{path.name}: UCI resource options differ for {engine.get('name')}")
        if not isinstance(limit, dict):
            raise VerificationError(f"{path.name}: missing engine limit")
        if mode == "fixed_nodes":
            if limit.get("nodes") != 100000 or "tc" in limit:
                raise VerificationError(
                    f"{path.name}: Fixed Nodes must be nodes=100000 with no tc; mixed resources detected"
                )
        elif mode == "fixed_time":
            tc = limit.get("tc")
            if (
                limit.get("nodes") != 0 or not isinstance(tc, dict)
                or tc.get("time") != 10000 or tc.get("increment") != 1000
            ):
                raise VerificationError(f"{path.name}: Fixed Time must be 10+1 with nodes=0")
        else:
            raise VerificationError(f"Unknown SEARCH-61 mode: {mode}")


def verify_remote_provenance(
    provenance: dict[str, Any],
    *,
    expected_harness_sha: str,
    get_json=None,
) -> dict[str, str]:
    """Verify GitHub Run/Artifact ownership against remote API data.

    Optional provenance schema:
      repository: "owner/repository"
      artifact_run_map: {artifact_id: run_id}
      artifact_digests: {artifact_id: sha256_hex}
      run_metadata: {run_id: {head_sha, head_branch, event, created_at}}

    Missing mappings or unavailable credentials are NOT TESTED, never PASS.
    """
    repository = provenance.get("repository")
    artifact_run_map = provenance.get("artifact_run_map")
    artifact_digests = provenance.get("artifact_digests")
    run_metadata = provenance.get("run_metadata")
    if (
        not isinstance(repository, str)
        or re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository) is None
        or not isinstance(artifact_run_map, dict)
        or not artifact_run_map
        or not isinstance(artifact_digests, dict)
        or not isinstance(run_metadata, dict)
    ):
        return {
            "status": "NOT TESTED",
            "detail": "Provenance lacks repository, artifact_run_map, artifact_digests, or run_metadata.",
        }

    artifact_ids = provenance.get("artifact_ids")
    run_ids = provenance.get("run_ids")
    if (
        not isinstance(artifact_ids, list)
        or not artifact_ids
        or any(not isinstance(item, str) or not item.isdecimal() for item in artifact_ids)
        or not isinstance(run_ids, list)
        or not run_ids
        or any(not isinstance(item, str) or not item.isdecimal() for item in run_ids)
    ):
        return {"status": "FAIL", "detail": "Remote provenance IDs must be numeric strings."}
    if len(set(artifact_ids)) != len(artifact_ids) or len(set(run_ids)) != len(run_ids):
        return {"status": "FAIL", "detail": "Remote provenance IDs contain duplicates."}
    if set(artifact_run_map) != set(artifact_ids):
        return {"status": "FAIL", "detail": "artifact_run_map does not cover exactly artifact_ids."}
    if set(artifact_run_map.values()) != set(run_ids):
        return {"status": "FAIL", "detail": "artifact_run_map Run IDs differ from provenance.run_ids."}
    if set(run_metadata) != set(run_ids):
        return {"status": "NOT TESTED", "detail": "run_metadata does not specify every referenced Run ID."}
    if set(artifact_digests) != set(artifact_ids):
        return {"status": "NOT TESTED", "detail": "artifact_digests does not specify every referenced Artifact ID."}

    try:
        _hex(expected_harness_sha, 40, "expected_harness_sha")
    except VerificationError as exc:
        return {"status": "FAIL", "detail": str(exc)}
    commit_shas = provenance.get("commit_shas")
    if not isinstance(commit_shas, dict) or commit_shas.get("harness_sha") != expected_harness_sha:
        return {
            "status": "FAIL",
            "detail": "Declared provenance harness SHA differs from the immutable experiment Harness SHA.",
        }

    if get_json is None:
        import os
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if not token:
            return {"status": "NOT TESTED", "detail": "No GITHUB_TOKEN/GH_TOKEN is available for remote verification."}

        def get_json(url: str):
            request = urllib.request.Request(
                url,
                headers={
                    "Accept": "application/vnd.github+json",
                    "Authorization": f"Bearer {token}",
                    "X-GitHub-Api-Version": "2022-11-28",
                    "User-Agent": "PyChess-SEARCH61-evidence-verifier",
                },
            )
            with urllib.request.urlopen(request, timeout=15) as response:
                return json.loads(response.read().decode("utf-8"))

    try:
        run_cache: dict[str, dict[str, Any]] = {}
        for artifact_id, run_id in artifact_run_map.items():
            expected = run_metadata[run_id]
            if not isinstance(expected, dict) or not all(
                isinstance(expected.get(field), str) and expected[field]
                for field in ("head_sha", "head_branch", "event", "created_at")
            ):
                return {
                    "status": "NOT TESTED",
                    "detail": f"run_metadata[{run_id}] lacks head_sha/head_branch/event/created_at.",
                }
            if expected["head_sha"] != expected_harness_sha:
                raise VerificationError(
                    f"Declared Run {run_id} head_sha differs from immutable Harness SHA: "
                    f"{expected['head_sha']} != {expected_harness_sha}"
                )
            run = run_cache.get(run_id)
            if run is None:
                run_url = f"https://api.github.com/repos/{repository}/actions/runs/{run_id}"
                run = get_json(run_url)
                run_cache[run_id] = run
            run_repository = run.get("repository") or {}
            actual_repo = run_repository.get("full_name")
            if not isinstance(actual_repo, str) or actual_repo.casefold() != repository.casefold():
                raise VerificationError(f"Run {run_id} belongs to repository {actual_repo!r}, not {repository}")
            expected_repository_id = provenance.get("repository_id")
            if expected_repository_id is not None and str(run_repository.get("id")) != str(expected_repository_id):
                raise VerificationError(
                    f"Run {run_id} repository ID mismatch: {run_repository.get('id')!r} != {expected_repository_id!r}"
                )
            if str(run.get("id")) != run_id:
                raise VerificationError(f"Run {run_id} API response returned a different Run ID")
            if run.get("head_sha") != expected_harness_sha:
                raise VerificationError(
                    f"Run {run_id} live head_sha differs from immutable Harness SHA: "
                    f"{run.get('head_sha')!r} != {expected_harness_sha!r}"
                )
            for field in ("head_sha", "head_branch", "event", "created_at"):
                if run.get(field) != expected[field]:
                    raise VerificationError(
                        f"Run {run_id} {field} mismatch: {run.get(field)!r} != {expected[field]!r}"
                    )
            if "run_attempt" in expected and run.get("run_attempt") != int(expected["run_attempt"]):
                raise VerificationError(
                    f"Run {run_id} run_attempt mismatch: {run.get('run_attempt')!r} != {expected['run_attempt']!r}"
                )
            if "workflow_id" in expected:
                if str(run.get("workflow_id")) != str(expected["workflow_id"]):
                    raise VerificationError(
                        f"Run {run_id} workflow_id mismatch: {run.get('workflow_id')!r} != {expected['workflow_id']!r}"
                    )
                if "workflow_path" in expected:
                    workflow = get_json(
                        f"https://api.github.com/repos/{repository}/actions/workflows/{expected['workflow_id']}"
                    )
                    if workflow.get("path") != expected["workflow_path"]:
                        raise VerificationError(
                            f"Run {run_id} workflow path mismatch: {workflow.get('path')!r} != {expected['workflow_path']!r}"
                        )
            artifact_url = (
                f"https://api.github.com/repos/{repository}/actions/runs/{run_id}/artifacts?per_page=100"
            )
            listing = get_json(artifact_url)
            artifacts = listing.get("artifacts")
            if not isinstance(artifacts, list):
                raise VerificationError(f"Run {run_id} artifact response has no artifact list")
            matches = [item for item in artifacts if str(item.get("id")) == artifact_id]
            if len(matches) != 1:
                raise VerificationError(f"Artifact {artifact_id} does not belong uniquely to Run {run_id}")
            artifact = matches[0]
            if artifact.get("expired") is not False:
                raise VerificationError(f"Artifact {artifact_id} is expired or expiry is unknown")
            artifact_workflow_run = artifact.get("workflow_run")
            if isinstance(artifact_workflow_run, dict):
                if str(artifact_workflow_run.get("id")) != run_id:
                    raise VerificationError(f"Artifact {artifact_id} workflow_run ID differs from Run {run_id}")
                if artifact_workflow_run.get("head_sha") != expected_harness_sha:
                    raise VerificationError(
                        f"Artifact {artifact_id} workflow_run head SHA differs from immutable Harness SHA"
                    )
                if expected_repository_id is not None:
                    for repository_field in ("repository_id", "head_repository_id"):
                        actual_id = artifact_workflow_run.get(repository_field)
                        if actual_id is None:
                            raise VerificationError(
                                f"Artifact {artifact_id} workflow_run is missing {repository_field}"
                            )
                        if str(actual_id) != str(expected_repository_id):
                            raise VerificationError(
                                f"Artifact {artifact_id} workflow_run {repository_field} mismatch: "
                                f"{actual_id!r} != {expected_repository_id!r}"
                            )
            elif expected_repository_id is not None:
                raise VerificationError(
                    f"Artifact {artifact_id} is missing workflow_run ownership metadata"
                )
            expected_names = provenance.get("artifact_names", {})
            if artifact_id in expected_names and artifact.get("name") != expected_names[artifact_id]:
                raise VerificationError(f"Artifact {artifact_id} name mismatch")
            expected_sizes = provenance.get("artifact_sizes", {})
            if artifact_id in expected_sizes and artifact.get("size_in_bytes") != expected_sizes[artifact_id]:
                raise VerificationError(f"Artifact {artifact_id} size mismatch")
            digest = artifact.get("digest")
            expected_digest = str(artifact_digests[artifact_id])
            if expected_digest.startswith("sha256:"):
                expected_digest = expected_digest[len("sha256:"):]
            _hex(expected_digest, 64, f"artifact_digests[{artifact_id}]")
            if digest not in (f"sha256:{expected_digest}", expected_digest):
                raise VerificationError(f"Artifact {artifact_id} digest mismatch")
        return {
            "status": "PASS",
            "detail": "Every Run belongs to the declared repository; Run metadata and Artifact membership/digests match.",
        }
    except VerificationError as exc:
        return {"status": "FAIL", "detail": str(exc)}
    except (OSError, urllib.error.URLError, TimeoutError, ValueError, KeyError, TypeError) as exc:
        return {"status": "NOT TESTED", "detail": f"GitHub API could not complete provenance verification: {exc}"}


def verify_state12(
    root: Path,
    *,
    classification: str,
    state_name: str = "state.json",
    provenance_name: str = "provenance.json",
    verify_remote: bool = False,
) -> dict[str, Any]:
    root = Path(root)
    checks: list[dict[str, str]] = []

    def add(name: str, status: str, detail: str) -> None:
        checks.append({"name": name, "status": status, "detail": detail})

    def verify(name: str, operation) -> Any:
        try:
            value = operation()
            add(name, "PASS", "Verified")
            return value
        except FileNotFoundError as exc:
            add(name, "BLOCKED", str(exc))
        except (OSError, UnicodeError, ValueError, TypeError, KeyError) as exc:
            add(name, "FAIL", str(exc))
        return None

    if classification not in {"original", "derived", "recovered"}:
        add("classification_argument", "FAIL", "Use original, derived, or recovered")
        classification = "unknown"
    else:
        add("classification_argument", "PASS", classification)

    if not root.is_dir():
        add("artifact_root", "BLOCKED", f"Artifact root does not exist: {root}")
        return _report(checks, classification, None)

    root_manifest = verify("root_artifact_manifest", lambda: _verify_inventory(root, "artifact-manifest.json"))
    state = verify("state_json", lambda: _load_json(root / state_name, state_name))
    provenance = verify("provenance_json", lambda: _load_json(root / provenance_name, provenance_name))

    if state is None or not isinstance(state, dict):
        add("state_schema", "BLOCKED", "State could not be loaded as a JSON object")
        return _report(checks, classification, provenance)
    if provenance is None or not isinstance(provenance, dict):
        add("provenance_schema", "BLOCKED", "Independent provenance JSON is unavailable")
        return _report(checks, classification, provenance)

    provenance_class = provenance.get("source_classification")
    if provenance_class != classification:
        add(
            "source_classification",
            "FAIL",
            f"CLI classification {classification!r} differs from provenance {provenance_class!r}",
        )
    else:
        add("source_classification", "PASS", f"Source is classified as {classification}")
    source_is_original = classification == "original"
    if source_is_original and provenance.get("capture_kind") != "original-run-output":
        add("original_capture_proof", "FAIL", "Original classification lacks original-run-output capture evidence")
        source_is_original = False
    elif source_is_original:
        add(
            "original_capture_proof", "NOT TESTED",
            "The capture declaration is metadata; independent GitHub run/artifact origin still needs remote verification",
        )
        source_is_original = False
    else:
        add("original_capture_proof", "PASS", "Derived/recovered data is explicitly not classified as original")

    # State checksum and fixed protocol envelope.
    def check_state_checksum():
        state_body = dict(state)
        stored = state_body.pop("state_sha256", None)
        _hex(stored, 64, "state_sha256")
        if stored != sha256_bytes(canonical_json(state_body)):
            raise VerificationError("Persisted state SHA256 mismatch")
    verify("state_sha256", check_state_checksum)

    identity = state.get("identity")
    if not isinstance(identity, dict):
        add("experiment_identity", "FAIL", "State identity is missing or malformed")
        identity = {}
    else:
        def check_identity():
            for key in (
                "baseline_sha", "candidate_sha", "harness_sha",
                "baseline_uci_blob_sha", "candidate_uci_blob_sha",
            ):
                _hex(identity.get(key), 40, key)
            for key in (
                "shared_uci_sha256", "fastchess_binary_sha256",
                "opening_sha256", "opening_order_sha256",
            ):
                _hex(identity.get(key), 64, key)
            if identity.get("opening_count") != 640 or not isinstance(identity.get("opening_order"), list):
                raise VerificationError("Experiment identity does not pin exactly 640 openings")
            if len(identity["opening_order"]) != 640:
                raise VerificationError("Experiment opening_order does not contain exactly 640 hashes")
            for index, digest in enumerate(identity["opening_order"], 1):
                _hex(digest, 64, f"opening_order[{index}]")
            if sha256_bytes(canonical_json(identity["opening_order"])) != identity["opening_order_sha256"]:
                raise VerificationError("opening_order list does not match opening_order_sha256")
            if identity.get("mode") not in {"fixed_nodes", "fixed_time"}:
                raise VerificationError("Experiment resource mode is invalid")
        verify("experiment_identity", check_identity)

    def check_opening_suite():
        opening_path = root / "openings.epd"
        if not opening_path.is_file() or opening_path.is_symlink():
            raise FileNotFoundError("Immutable openings.epd is missing or unsafe")
        lines = opening_path.read_text(encoding="utf-8").splitlines()
        if len(lines) != 640 or len(set(lines)) != 640:
            raise VerificationError("Opening suite must contain 640 unique source EPD lines")
        if any(len(line.split()) != 4 for line in lines):
            raise VerificationError("Opening suite contains a line that is not four-field EPD")
        payload = ("\n".join(lines) + "\n").encode("utf-8")
        if sha256_bytes(payload) != identity.get("opening_sha256"):
            raise VerificationError("Opening file SHA256 differs from immutable experiment identity")
        ordered_hashes = _fastchess_opening_order(
            [sha256_bytes(line.encode("utf-8")) for line in lines],
            identity.get("opening_seed"),
        )
        if ordered_hashes != identity.get("opening_order"):
            raise VerificationError("Opening order differs from Fastchess mt19937_64 seeded order")
        return lines
    opening_lines = verify("opening_suite_and_order", check_opening_suite)
    ordered_opening_lines = (
        _fastchess_opening_order(opening_lines, identity.get("opening_seed"))
        if opening_lines is not None and isinstance(identity, dict)
        else None
    )

    batches = state.get("batches")
    if not isinstance(batches, list) or not batches:
        add("batch_ledger", "FAIL", "State batch ledger is missing or empty")
        batches = []
    batch_by_id: dict[str, dict[str, Any]] = {}
    batch_manifest_by_id: dict[str, dict[str, Any]] = {}
    batch_events_by_id: dict[str, dict[str, Any]] = {}
    for batch in batches:
        if not isinstance(batch, dict):
            add("batch_ledger_entry", "FAIL", "Non-object batch ledger entry")
            continue
        batch_id = batch.get("batch_id")
        if not isinstance(batch_id, str) or not batch_id or batch_id in batch_by_id:
            add("batch_ledger_entry", "FAIL", f"Invalid/duplicate batch ID: {batch_id!r}")
            continue
        batch_by_id[batch_id] = batch
        try:
            _hex(batch.get("manifest_sha256"), 64, f"{batch_id}.manifest_sha256")
            if batch.get("complete") is not True:
                raise VerificationError(f"{batch_id}: ledger does not mark the batch complete")
            run_id = batch.get("run_id")
            if not isinstance(run_id, str) or not run_id.isdecimal():
                raise VerificationError(f"{batch_id}: run_id is not a numeric GitHub Actions run ID")
            manifest = _verify_batch_directory(
                root / "batches" / batch_id, state.get("experiment_id"), batch_id
            )
            manifest_sha = sha256_bytes(canonical_json(manifest))
            if manifest_sha != batch["manifest_sha256"]:
                raise VerificationError(f"{batch_id}: manifest hash differs from state ledger")
            batch_manifest_by_id[batch_id] = manifest
            add(f"batch_manifest:{batch_id}", "PASS", "Manifest, inventory, file sizes and SHA256 verified")
        except (OSError, UnicodeError, ValueError, TypeError, KeyError) as exc:
            add(f"batch_manifest:{batch_id}", "FAIL", str(exc))
            continue
        try:
            _resource_config_check(
                root / "batches" / batch_id / "config.input.json",
                identity.get("mode"),
            )
            _resource_config_check(
                root / "batches" / batch_id / "config.output.json",
                identity.get("mode"),
            )
            add(
                f"resource_config:{batch_id}", "PASS",
                f"Input/output configuration both satisfy {identity.get('mode')} resource semantics",
            )
        except (OSError, UnicodeError, ValueError, TypeError, KeyError) as exc:
            add(f"resource_config:{batch_id}", "FAIL", str(exc))

    # Verify all run IDs and immutable Git commit pins against external provenance metadata.
    def check_provenance_ids():
        run_ids = provenance.get("run_ids")
        artifact_ids = provenance.get("artifact_ids")
        if not isinstance(run_ids, list) or not run_ids or any(
            not isinstance(value, str) or not value.isdecimal() for value in run_ids
        ):
            raise VerificationError("provenance.run_ids must be a non-empty list of numeric IDs")
        if set(run_ids) != {item.get("run_id") for item in batch_by_id.values()}:
            raise VerificationError("Provenance run IDs differ from batch-ledger run IDs")
        if not isinstance(artifact_ids, list) or not artifact_ids or any(
            not isinstance(value, str) or not value.isdecimal() for value in artifact_ids
        ):
            raise VerificationError("provenance.artifact_ids must be a non-empty list of numeric IDs")
        source_artifact_id = provenance.get("source_artifact_id")
        if source_artifact_id not in artifact_ids:
            raise VerificationError("source_artifact_id is absent from provenance.artifact_ids")
        commit_shas = provenance.get("commit_shas")
        if not isinstance(commit_shas, dict):
            raise VerificationError("provenance.commit_shas is missing")
        expected = {
            "baseline_sha": identity.get("baseline_sha"),
            "candidate_sha": identity.get("candidate_sha"),
            "harness_sha": identity.get("harness_sha"),
        }
        if commit_shas != expected:
            raise VerificationError("Provenance commit SHAs differ from immutable experiment identity")
    verify("run_artifact_and_commit_provenance", check_provenance_ids)
    remote = verify_remote_provenance(
        provenance, expected_harness_sha=identity.get("harness_sha")
    ) if verify_remote else {
        "status": "NOT TESTED",
        "detail": "Remote verification was not requested; local IDs do not prove GitHub ownership or Artifact membership.",
    }
    add("remote_artifact_id_resolution", remote["status"], remote["detail"])
    add(
        "engine_source_git_blob_sha1",
        "NOT TESTED",
        "Baseline/candidate source blobs are not included as byte-identical files in this evidence package; recorded 40-hex values are format-checked only.",
    )

    def check_pair_ledger():
        pairs = state.get("pairs")
        if not isinstance(pairs, dict):
            raise VerificationError("State pair ledger is not an object")
        if set(pairs) != {str(i) for i in range(1, PAIR_COUNT + 1)}:
            raise VerificationError("State must contain exactly contiguous pair IDs 1 through 12")
        if state.get("target_pairs") != 640 or state.get("completed_pairs") != PAIR_COUNT:
            raise VerificationError("State counters do not describe a 12-of-640 checkpoint")
        if state.get("last_completed_pair_id") != PAIR_COUNT:
            raise VerificationError("last_completed_pair_id is not 12")
        if state.get("quarantined_pairs") != {}:
            raise VerificationError("State contains quarantined pairs")
        canonical_game_ids: set[int] = set()
        batch_local_ids: set[tuple[str, int]] = set()
        for pair_id in range(1, PAIR_COUNT + 1):
            pair = pairs[str(pair_id)]
            if not isinstance(pair, dict) or pair.get("pair_id") != pair_id or pair.get("status") != "complete":
                raise VerificationError(f"Pair {pair_id} is not a complete ledger record")
            expected_opening = identity["opening_order"][pair_id - 1]
            if pair.get("opening_sha256") != expected_opening:
                raise VerificationError(f"Pair {pair_id} does not use its pinned opening-order hash")
            games = pair.get("games")
            if not isinstance(games, dict) or set(games) != {"candidate_white", "candidate_black"}:
                raise VerificationError(f"Pair {pair_id} does not contain both Candidate colors")
            for color in ("candidate_white", "candidate_black"):
                game = games[color]
                if not isinstance(game, dict) or game.get("status") != "complete":
                    raise VerificationError(f"Pair {pair_id}/{color} is not complete")
                expected_game_id = 2 * pair_id - 1 if color == "candidate_white" else 2 * pair_id
                if game.get("game_id") != expected_game_id or isinstance(game.get("game_id"), bool):
                    raise VerificationError(f"Pair {pair_id}/{color} has an invalid canonical game ID")
                if expected_game_id in canonical_game_ids:
                    raise VerificationError(f"Duplicate canonical game ID {expected_game_id}")
                canonical_game_ids.add(expected_game_id)
                if game.get("result") not in ("W", "D", "L"):
                    raise VerificationError(f"Pair {pair_id}/{color} has an invalid Candidate W/D/L")
                batch_id = game.get("batch_id")
                if batch_id not in batch_by_id:
                    raise VerificationError(f"Pair {pair_id}/{color} references an unregistered batch")
                fastchess_id = game.get("fastchess_game_id")
                if isinstance(fastchess_id, bool) or not isinstance(fastchess_id, int) or fastchess_id <= 0:
                    raise VerificationError(f"Pair {pair_id}/{color} has an invalid Fastchess game ID")
                local_key = (batch_id, fastchess_id)
                if local_key in batch_local_ids:
                    raise VerificationError(f"Duplicate Fastchess game ID within batch: {local_key}")
                batch_local_ids.add(local_key)
                evidence = game.get("evidence")
                if not isinstance(evidence, dict):
                    raise VerificationError(f"Pair {pair_id}/{color} has no evidence hash set")
                manifest = batch_manifest_by_id.get(batch_id)
                if manifest is None:
                    raise VerificationError(f"Pair {pair_id}/{color} batch files were not verified")
                digest = batch_by_id[batch_id]["manifest_sha256"]
                if evidence.get("manifest_sha256") != digest:
                    raise VerificationError(f"Pair {pair_id}/{color} manifest evidence hash mismatch")
                files = manifest["files"]
                if evidence.get("pgn_sha256") != files["games.pgn"]["sha256"]:
                    raise VerificationError(f"Pair {pair_id}/{color} PGN evidence hash mismatch")
                if evidence.get("events_sha256") != files["events.ndjson"]["sha256"]:
                    raise VerificationError(f"Pair {pair_id}/{color} NDJSON evidence hash mismatch")
        if len(canonical_game_ids) != GAME_COUNT:
            raise VerificationError("Pair ledger does not contain exactly 24 unique canonical games")
        return batch_local_ids
    batch_local_ids = verify("12_pair_24_game_ledger", check_pair_ledger)

    # Verify each committed batch's real Fastchess records and PGN games.
    if batch_local_ids is not None:
        all_started = 0
        all_finished = 0
        for batch_id, manifest in batch_manifest_by_id.items():
            batch_dir = root / "batches" / batch_id
            try:
                events_path = batch_dir / "events.ndjson"
                raw = events_path.read_bytes()
                if raw and not raw.endswith(b"\n"):
                    raise VerificationError(f"{batch_id}: NDJSON final line is truncated")
                events = []
                for line_no, line in enumerate(raw.splitlines(), 1):
                    try:
                        event = json.loads(line)
                    except (UnicodeError, json.JSONDecodeError) as exc:
                        raise VerificationError(f"{batch_id}: malformed NDJSON line {line_no}: {exc}") from exc
                    if not isinstance(event, dict) or not isinstance(event.get("event"), str):
                        raise VerificationError(f"{batch_id}: invalid event record at line {line_no}")
                    events.append(event)
                starts: dict[int, dict[str, Any]] = {}
                finishes: dict[int, dict[str, Any]] = {}
                for event in events:
                    if event["event"] == "game_started":
                        gid = event.get("game")
                        if isinstance(gid, bool) or not isinstance(gid, int) or gid <= 0 or gid in starts:
                            raise VerificationError(f"{batch_id}: duplicate/invalid game_started ID {gid!r}")
                        starts[gid] = event
                    elif event["event"] == "game_finished":
                        gid = event.get("game")
                        if isinstance(gid, bool) or not isinstance(gid, int) or gid <= 0 or gid in finishes:
                            raise VerificationError(f"{batch_id}: duplicate/invalid game_finished ID {gid!r}")
                        finishes[gid] = event
                if not set(finishes).issubset(starts):
                    raise VerificationError(f"{batch_id}: game_finished without matching game_started")
                pgn_games = _parse_pgn(batch_dir / "games.pgn", starts)
                if set(pgn_games) != set(finishes):
                    raise VerificationError(f"{batch_id}: PGN GameId set differs from finished-game event set")
                moves_by_game: dict[int, list[dict[str, Any]]] = {}
                for event in events:
                    if event["event"] == "move":
                        gid = event.get("game")
                        if gid not in starts:
                            raise VerificationError(f"{batch_id}: move event references unknown game {gid!r}")
                        moves_by_game.setdefault(gid, []).append(event)
                for gid, game_info in pgn_games.items():
                    start = starts[gid]
                    finish = finishes[gid]
                    if game_info["headers"].get("White") != start.get("white"):
                        raise VerificationError(f"{batch_id}: PGN White differs for game {gid}")
                    if game_info["headers"].get("Black") != start.get("black"):
                        raise VerificationError(f"{batch_id}: PGN Black differs for game {gid}")
                    if game_info["headers"].get("FEN"):
                        if _canonical_fen_state(game_info["headers"]["FEN"]) != _canonical_fen_state(start.get("start_fen", "")):
                            raise VerificationError(
                                f"{batch_id}: PGN six-field FEN (including counters) differs from game_started for {gid}"
                            )
                    if game_info["result"] != finish.get("result"):
                        raise VerificationError(f"{batch_id}: PGN result differs from NDJSON for game {gid}")
                    move_events = sorted(moves_by_game.get(gid, []), key=lambda item: item.get("ply", 0))
                    if len(move_events) != len(game_info["moves"]) or len(move_events) != finish.get("plies"):
                        raise VerificationError(f"{batch_id}: PGN/NDJSON ply count differs for game {gid}")
                    if [item.get("move") for item in move_events] != game_info["moves"]:
                        raise VerificationError(f"{batch_id}: PGN and NDJSON move sequences differ for game {gid}")
                    current_fen = game_info["headers"].get("FEN") or start["start_fen"]
                    board = chess.Board(current_fen)
                    for ply, move_event in enumerate(move_events, 1):
                        if move_event.get("ply") != ply:
                            raise VerificationError(f"{batch_id}: non-contiguous ply sequence for game {gid}")
                        move = chess.Move.from_uci(move_event["move"])
                        if not board.is_legal(move):
                            raise VerificationError(f"{batch_id}: illegal move {move_event['move']} in game {gid}")
                        board.push(move)
                        if move_event.get("fen") != board.fen(en_passant="legal"):
                            raise VerificationError(f"{batch_id}: move FEN mismatch in game {gid} ply {ply}")
                # Cross-link every ledger leg to its exact local Fastchess game.
                for pair_id in range(1, PAIR_COUNT + 1):
                    pair = state["pairs"][str(pair_id)]
                    for color, game in pair["games"].items():
                        if game["batch_id"] != batch_id:
                            continue
                        gid = game["fastchess_game_id"]
                        start = starts.get(gid)
                        finish = finishes.get(gid)
                        pgn = pgn_games.get(gid)
                        if start is None or finish is None or pgn is None:
                            raise VerificationError(f"{batch_id}: ledger game {gid} is absent from source evidence")
                        expected_names = (
                            ("PyChess-candidate", "PyChess-baseline")
                            if color == "candidate_white"
                            else ("PyChess-baseline", "PyChess-candidate")
                        )
                        if (start.get("white"), start.get("black")) != expected_names:
                            raise VerificationError(f"{batch_id}: Candidate color mapping mismatch for game {gid}")
                        candidate_outcome = _candidate_result(finish["result"], color)
                        if candidate_outcome != game["result"]:
                            raise VerificationError(f"{batch_id}: Candidate result mismatch for game {gid}")
                        if start.get("round") != pair_id:
                            raise VerificationError(f"{batch_id}: Fastchess round does not equal pair {pair_id}")
                        if ordered_opening_lines is not None:
                            expected_opening_hash = sha256_bytes(
                                ordered_opening_lines[pair_id - 1].encode("utf-8")
                            )
                            if pair["opening_sha256"] != expected_opening_hash:
                                raise VerificationError(f"Pair {pair_id}: source opening hash differs from shuffled suite")
                            expected_line = ordered_opening_lines[pair_id - 1]
                            if _canonical_epd(start["start_fen"]) != _canonical_epd(expected_line):
                                raise VerificationError(f"{batch_id}: game {gid} start position differs from pinned opening")
                all_started += len(starts)
                all_finished += len(finishes)
                add(f"pgn_ndjson:{batch_id}", "PASS", f"{len(pgn_games)} PGN games match event IDs, colors, outcomes and legal moves")
            except (OSError, UnicodeError, ValueError, TypeError, KeyError) as exc:
                add(f"pgn_ndjson:{batch_id}", "FAIL", str(exc))
        add(
            "total_game_evidence",
            "PASS" if all_finished == GAME_COUNT and all_started == GAME_COUNT else "FAIL",
            f"started={all_started}, finished={all_finished}, required_exact={GAME_COUNT}",
        )

    # Hash-chain replay: every registered batch must have exactly one matching commit event.
    def check_event_chain():
        entries = _verify_event_chain(root / "events.chain.ndjson", state)
        commits: dict[str, str] = {}
        for entry in entries:
            event = entry["event"]
            if not isinstance(event, dict):
                raise VerificationError("Event-chain event payload is not an object")
            if event.get("kind") == "batch_committed":
                batch_id = event.get("batch_id")
                digest = event.get("manifest_sha256")
                if batch_id in commits:
                    raise VerificationError(f"Duplicate batch_committed event for {batch_id}")
                if batch_id not in batch_by_id or batch_by_id[batch_id]["manifest_sha256"] != digest:
                    raise VerificationError(f"Event-chain batch reference/hash is not registered: {batch_id}")
                commits[batch_id] = digest
        if set(commits) != set(batch_by_id):
            raise VerificationError("Event chain does not commit exactly the registered batch set")
        if entries and entries[-1]["event"].get("completed_pairs") != state.get("completed_pairs"):
            raise VerificationError("Final event-chain completed_pairs differs from state")
    verify("event_chain_integrity_and_replay", check_event_chain)
    rebuilt = verify(
        "event_rebuilt_ledger",
        lambda: _rebuild_committed_pair_ledger(
            root, state, batch_by_id, batch_manifest_by_id, ordered_opening_lines
        ),
    )
    if rebuilt is not None:
        checks[-1]["detail"] = json.dumps(
            {"statistics": rebuilt["statistics"], "evidence_totals": rebuilt["evidence_totals"]},
            ensure_ascii=False, sort_keys=True,
        )

    return _report(checks, classification, provenance, source_is_original=source_is_original)


def _report(
    checks: list[dict[str, str]],
    classification: str,
    provenance: Any,
    *,
    source_is_original: bool | None = None,
) -> dict[str, Any]:
    statuses = {item["status"] for item in checks}
    overall = "FAIL" if "FAIL" in statuses else (
        "BLOCKED" if {"BLOCKED", "NOT TESTED"} & statuses else "PASS"
    )
    if source_is_original is None:
        source_is_original = False
    return {
        "overall": overall,
        "source_classification": classification,
        "source_is_original": bool(source_is_original),
        "source_artifact_id": provenance.get("source_artifact_id") if isinstance(provenance, dict) else None,
        "checks": checks,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="Extracted artifact root")
    parser.add_argument("--classification", choices=("original", "derived", "recovered"), required=True)
    parser.add_argument("--state-file", default="state.json")
    parser.add_argument("--provenance-file", default="provenance.json")
    parser.add_argument("--verify-remote", action="store_true", help="Resolve GitHub Run/Artifact provenance using read-only API requests.")
    args = parser.parse_args()
    report = verify_state12(
        args.root,
        classification=args.classification,
        state_name=args.state_file,
        provenance_name=args.provenance_file,
        verify_remote=args.verify_remote,
    )
    print(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2))
    return 0 if report["overall"] == "PASS" else (1 if report["overall"] == "FAIL" else 2)


if __name__ == "__main__":
    raise SystemExit(main())
