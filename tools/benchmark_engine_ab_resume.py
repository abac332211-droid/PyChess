"""Fail-closed persistence and exact statistics primitives for SEARCH-61 resume."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
from typing import Any

SCHEMA_VERSION = 1
BASELINE_SHA = "4d6c19a78d00b71edcbed1f3898df10c04a67631"
CANDIDATE_SHA = "95bb9f9b410936c8c9e6b946f543bb3a00e92faf"
UCI_BLOB_SHA = "7f3527d40b96c2db0ba6a9f7374437670a1e2a14"
OPENING_SEED = 20261225
PROTOCOL = {
    "fixed_nodes_per_move": 100000, "fixed_time_control": "10+1",
    "threads": 1, "hash_mb": 32, "concurrency": 1,
    "max_pairs": 640, "games_per_pair": 2,
    "sprt": {"model": "logistic", "statistics": "pentanomial",
             "elo0": 0.0, "elo1": 2.0, "alpha": 0.05, "beta": 0.05},
}
BINS = ("LL", "LD", "WL_DD", "WD", "WW")
COLORS = ("candidate_white", "candidate_black")
REQUIRED_FILES = (
    "games.pgn", "events.ndjson", "fastchess.log", "stdout.txt", "stderr.txt",
    "config.input.json", "config.output.json", "command.json", "validation.json",
)
ZERO_HASH = "0" * 64


class ResumeError(RuntimeError):
    """Persisted experiment data failed validation."""


def canonical_json(value: Any) -> bytes:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ResumeError(f"Non-canonical JSON value: {exc}") from exc


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _hex(value: Any, size: int, label: str) -> None:
    if not isinstance(value, str) or len(value) != size or any(c not in "0123456789abcdef" for c in value):
        raise ResumeError(f"{label} must be {size} lowercase hexadecimal characters")


def fastchess_opening_order(items: list[str], seed: int) -> list[str]:
    """Reproduce Fastchess v1.8.3-alpha Openings::shuffle(std::mt19937_64)."""
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= (1 << 64) - 1:
        raise ResumeError("Fastchess opening seed must be an unsigned 64-bit integer")
    mt = [0] * 312
    mt[0] = seed
    for index in range(1, 312):
        previous = mt[index - 1]
        mt[index] = (6364136223846793005 * (previous ^ (previous >> 62)) + index) & ((1 << 64) - 1)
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
        return value & ((1 << 64) - 1)

    ordered = list(items)
    for index in range(max(0, len(ordered) - 1)):
        selected = index + next_uint64() % (len(ordered) - index)
        ordered[index], ordered[selected] = ordered[selected], ordered[index]
    return ordered


def validate_identity(identity: dict[str, Any]) -> dict[str, Any]:
    required = {
        "baseline_sha", "candidate_sha", "harness_sha",
        "baseline_uci_blob_sha", "candidate_uci_blob_sha", "shared_uci_sha256",
        "fastchess_version", "fastchess_binary_sha256",
        "opening_seed", "opening_sha256", "opening_order_sha256", "opening_order",
        "opening_count", "mode", "protocol",
    }
    if not isinstance(identity, dict) or set(identity) != required:
        raise ResumeError("Experiment identity fields are missing or unexpected")
    if identity["baseline_sha"] != BASELINE_SHA or identity["candidate_sha"] != CANDIDATE_SHA:
        raise ResumeError("Baseline/Candidate SHA differs from the locked SEARCH-61 identity")
    for key in ("baseline_sha", "candidate_sha", "harness_sha",
                "baseline_uci_blob_sha", "candidate_uci_blob_sha"):
        _hex(identity[key], 40, key)
    if identity["baseline_uci_blob_sha"] != UCI_BLOB_SHA or identity["candidate_uci_blob_sha"] != UCI_BLOB_SHA:
        raise ResumeError("Original Baseline/Candidate UCI blobs are not the common pinned blob")
    for key in ("shared_uci_sha256", "fastchess_binary_sha256",
                "opening_sha256", "opening_order_sha256"):
        _hex(identity[key], 64, key)
    version_text = identity["fastchess_version"]
    if (
        not isinstance(version_text, str)
        or "1.8.3" not in version_text
        or "alpha" not in version_text.lower()
    ):
        raise ResumeError("Fastchess is not the pinned v1.8.3-alpha build")
    _hex(identity["opening_order_sha256"], 64, "opening_order_sha256")
    if not isinstance(identity["opening_order"], list) or len(identity["opening_order"]) != 640:
        raise ResumeError("Opening order must contain exactly 640 opening hashes")
    for index, opening_hash in enumerate(identity["opening_order"], 1):
        _hex(opening_hash, 64, f"opening_order[{index}]")
    if sha256_bytes(canonical_json(identity["opening_order"])) != identity["opening_order_sha256"]:
        raise ResumeError("Opening order list does not match its SHA256")
    if identity["opening_seed"] != OPENING_SEED or identity["opening_count"] != 640:
        raise ResumeError("Opening seed/corpus differs from the locked SEARCH-61 experiment")
    if identity["mode"] not in ("fixed_nodes", "fixed_time") or identity["protocol"] != PROTOCOL:
        raise ResumeError("Resource or statistical protocol differs from the locked SEARCH-61 protocol")
    return copy.deepcopy(identity)


def build_experiment_identity(
    *,
    harness_sha: str,
    shared_uci_bytes: bytes,
    fastchess_version: str,
    fastchess_binary: Path,
    opening_epd_lines: list[str],
    mode: str,
) -> dict[str, Any]:
    """Build a complete immutable identity from the exact files used by the runner."""
    _hex(harness_sha, 40, "harness_sha")
    if not isinstance(shared_uci_bytes, bytes) or not shared_uci_bytes:
        raise ResumeError("Shared UCI overlay bytes are missing")
    if len(opening_epd_lines) != 640 or any(not isinstance(line, str) or not line.strip() for line in opening_epd_lines):
        raise ResumeError("SEARCH-61 opening suite must contain exactly 640 non-empty EPD lines")
    if len(set(opening_epd_lines)) != 640:
        raise ResumeError("SEARCH-61 opening suite contains duplicate EPD lines")
    binary_path = Path(fastchess_binary)
    if not binary_path.is_file():
        raise ResumeError("Pinned Fastchess binary is missing")
    base_order = [sha256_bytes(line.encode("utf-8")) for line in opening_epd_lines]
    randomized_order = fastchess_opening_order(base_order, OPENING_SEED)
    order_sha = sha256_bytes(canonical_json(randomized_order))
    opening_payload = ("\n".join(opening_epd_lines) + "\n").encode("utf-8")
    identity = {
        "baseline_sha": BASELINE_SHA,
        "candidate_sha": CANDIDATE_SHA,
        "harness_sha": harness_sha,
        "baseline_uci_blob_sha": UCI_BLOB_SHA,
        "candidate_uci_blob_sha": UCI_BLOB_SHA,
        "shared_uci_sha256": sha256_bytes(shared_uci_bytes),
        "fastchess_version": fastchess_version,
        "fastchess_binary_sha256": file_sha256(binary_path),
        "opening_seed": OPENING_SEED,
        "opening_sha256": sha256_bytes(opening_payload),
        "opening_order_sha256": order_sha,
        "opening_order": randomized_order,
        "opening_count": len(opening_epd_lines),
        "mode": mode,
        "protocol": copy.deepcopy(PROTOCOL),
    }
    return validate_identity(identity)


def get_experiment_id(identity: dict[str, Any]) -> str:
    return sha256_bytes(canonical_json(validate_identity(identity)))


def new_state(identity: dict[str, Any]) -> dict[str, Any]:
    pinned = validate_identity(identity)
    return {
        "schema_version": SCHEMA_VERSION,
        "experiment_id": get_experiment_id(pinned),
        "identity": pinned,
        "status": "ready",
        "target_pairs": 640,
        "completed_pairs": 0,
        "last_completed_pair_id": None,
        "pairs": {},
        "batches": [],
        "event_chain_count": 0,
        "event_chain_tip": ZERO_HASH,
        "quarantined_pairs": {},
        "state_sha256": "",
    }


def atomic_write_json(path: Path, value: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, dict) and "identity" in value and "schema_version" in value:
        value.pop("state_sha256", None)
        value["state_sha256"] = sha256_bytes(canonical_json(value))
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
        try:
            dfd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        except OSError:
            pass
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load_state(path: Path, expected_identity: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        state = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ResumeError(f"Cannot read persisted state: {exc}") from exc
    if not isinstance(state, dict) or state.get("schema_version") != SCHEMA_VERSION:
        raise ResumeError("Unsupported experiment-state schema")
    stored_state_sha = state.pop("state_sha256", None)
    if not isinstance(stored_state_sha, str) or stored_state_sha != sha256_bytes(canonical_json(state)):
        raise ResumeError("Persisted experiment-state SHA256 mismatch")
    state["state_sha256"] = stored_state_sha
    identity = validate_identity(state.get("identity"))
    if state.get("experiment_id") != get_experiment_id(identity):
        raise ResumeError("Experiment ID does not match immutable identity")
    if expected_identity is not None and identity != validate_identity(expected_identity):
        raise ResumeError("SHA, seed, resources or other experiment identity changed")
    if state.get("target_pairs") != 640 or not isinstance(state.get("pairs"), dict):
        raise ResumeError("Malformed target pair count or pair ledger")
    if not isinstance(state.get("batches"), list) or not isinstance(state.get("quarantined_pairs"), dict):
        raise ResumeError("Malformed batch or quarantine ledger")
    stored_completed = state.get("completed_pairs")
    stored_last = state.get("last_completed_pair_id")
    _validate_pair_ledger(state)
    _refresh_pair_counters(state)
    if stored_completed != state["completed_pairs"] or stored_last != state["last_completed_pair_id"]:
        raise ResumeError("Persisted pair counters disagree with the pair ledger")
    return state


def verify_event_chain(path: Path, state: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    path = Path(path)
    raw = path.read_bytes() if path.exists() else b""
    if raw and not raw.endswith(b"\n"):
        raise ResumeError("Event-chain final NDJSON record is truncated")
    entries = []
    previous = ZERO_HASH
    for sequence, line in enumerate(raw.splitlines(), 1):
        try:
            record = json.loads(line)
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ResumeError(f"Malformed event-chain record {sequence}: {exc}") from exc
        if not isinstance(record, dict) or set(record) != {"sequence", "previous_sha256", "event", "sha256"}:
            raise ResumeError(f"Invalid event-chain record {sequence}")
        body = {key: record[key] for key in ("sequence", "previous_sha256", "event")}
        digest = sha256_bytes(canonical_json(body))
        if record["sequence"] != sequence or record["previous_sha256"] != previous or record["sha256"] != digest:
            raise ResumeError(f"Event-chain link/hash mismatch at record {sequence}")
        previous = digest
        entries.append(record)
    if state is not None:
        tip = entries[-1]["sha256"] if entries else ZERO_HASH
        if state.get("event_chain_count") != len(entries) or state.get("event_chain_tip") != tip:
            raise ResumeError("Event-chain tail differs from persisted state checkpoint")
    return entries


def reconcile_event_chain(path: Path, state: dict[str, Any]) -> list[dict[str, Any]]:
    """Accept only a hash-valid journal tail whose commits are already in the state.

    The batch state is atomically persisted before its batch_committed journal event.
    Therefore a journal that is one event ahead can be reconciled without losing
    evidence, provided every extra event references an identical registered Manifest.
    """
    entries = verify_event_chain(path)
    checkpoint_count = state.get("event_chain_count")
    checkpoint_tip = state.get("event_chain_tip")
    if isinstance(checkpoint_count, bool) or not isinstance(checkpoint_count, int) or checkpoint_count < 0:
        raise ResumeError("Invalid persisted event-chain count")
    if checkpoint_count > len(entries):
        raise ResumeError("Persisted state points beyond the durable event journal")
    prior_tip = entries[checkpoint_count - 1]["sha256"] if checkpoint_count else ZERO_HASH
    if prior_tip != checkpoint_tip:
        raise ResumeError("Persisted event-chain checkpoint is not a prefix of the durable journal")
    batches = {item["batch_id"]: item["manifest_sha256"] for item in state["batches"]}
    for record in entries[checkpoint_count:]:
        event = record["event"]
        if not isinstance(event, dict) or event.get("kind") != "batch_committed":
            raise ResumeError("Uncheckpointed event is not a reconcilable batch commit")
        batch_id = event.get("batch_id")
        digest = event.get("manifest_sha256")
        if not isinstance(batch_id, str) or batches.get(batch_id) != digest:
            raise ResumeError("Uncheckpointed batch event does not match a registered Manifest")
        if event.get("completed_pairs") != state.get("completed_pairs"):
            raise ResumeError("Uncheckpointed batch event completion count conflicts with state")
    state["event_chain_count"] = len(entries)
    state["event_chain_tip"] = entries[-1]["sha256"] if entries else ZERO_HASH
    return entries


def append_event(path: Path, state: dict[str, Any], event: dict[str, Any]) -> str:
    if not isinstance(event, dict) or not event:
        raise ResumeError("Event must be a non-empty object")
    entries = verify_event_chain(path, state)
    previous = entries[-1]["sha256"] if entries else ZERO_HASH
    body = {"sequence": len(entries) + 1, "previous_sha256": previous, "event": copy.deepcopy(event)}
    record = {**body, "sha256": sha256_bytes(canonical_json(body))}
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab") as stream:
        stream.write(canonical_json(record) + b"\n")
        stream.flush()
        os.fsync(stream.fileno())
    state["event_chain_count"] = record["sequence"]
    state["event_chain_tip"] = record["sha256"]
    return record["sha256"]


def create_batch_manifest(directory: Path, experiment: str, batch_id: str) -> dict[str, Any]:
    directory = Path(directory)
    if not directory.is_dir():
        raise ResumeError("Batch directory is missing")
    files = {}
    entries = list(directory.iterdir())
    for name in REQUIRED_FILES:
        path = directory / name
        if path.is_file() and not path.is_symlink():
            files[name] = {"sha256": file_sha256(path), "size": path.stat().st_size}
    missing = sorted(set(REQUIRED_FILES) - set(files))
    extras = sorted(
        item.name for item in entries
        if item.name != "manifest.json" and (
            item.is_symlink() or not item.is_file() or item.name not in REQUIRED_FILES
        )
    )
    manifest = {
        "schema_version": SCHEMA_VERSION, "experiment_id": experiment, "batch_id": batch_id,
        "required_files": list(REQUIRED_FILES), "files": files,
        "missing_files": missing, "unexpected_files": extras,
        "complete": not missing and not extras,
    }
    atomic_write_json(directory / "manifest.json", manifest)
    return manifest


def hash_manifest(manifest: dict[str, Any]) -> str:
    return sha256_bytes(canonical_json(manifest))


def verify_batch_manifest(directory: Path, experiment: str | None = None, *, require_complete: bool = True) -> dict[str, Any]:
    directory = Path(directory)
    try:
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ResumeError(f"Cannot read batch manifest: {exc}") from exc
    if not isinstance(manifest, dict) or manifest.get("schema_version") != SCHEMA_VERSION:
        raise ResumeError("Invalid batch manifest schema")
    if experiment is not None and manifest.get("experiment_id") != experiment:
        raise ResumeError("Artifact belongs to a different experiment")
    files = manifest.get("files")
    if not isinstance(files, dict):
        raise ResumeError("Malformed manifest file table")
    entries = [item for item in directory.iterdir() if item.name != "manifest.json"]
    if any(item.is_symlink() or not item.is_file() for item in entries):
        raise ResumeError("Batch evidence directory contains a symlink or non-regular entry")
    expected = set(files)
    actual = {item.name for item in entries}
    if expected != actual:
        raise ResumeError(f"Manifest inventory mismatch: missing={sorted(expected-actual)}, extra={sorted(actual-expected)}")
    for name, record in files.items():
        if Path(name).name != name or not isinstance(record, dict):
            raise ResumeError(f"Unsafe manifest entry {name!r}")
        path = directory / name
        if path.stat().st_size != record.get("size") or file_sha256(path) != record.get("sha256"):
            raise ResumeError(f"SHA256/size mismatch for {name}")
    missing = manifest.get("missing_files")
    if not isinstance(missing, list) or set(missing) != set(REQUIRED_FILES) - expected:
        raise ResumeError("Manifest missing-file list is inconsistent")
    if manifest.get("unexpected_files") != []:
        raise ResumeError("Manifest records unexpected files")
    complete = not missing and expected == set(REQUIRED_FILES)
    if bool(manifest.get("complete")) != complete:
        raise ResumeError("Manifest completion flag is inconsistent")
    if require_complete and not complete:
        raise ResumeError(f"Batch is incomplete: {missing}")
    return manifest


def register_batch(state: dict[str, Any], batch_id: str, manifest: dict[str, Any], run_id: str) -> bool:
    if manifest.get("experiment_id") != state.get("experiment_id") or manifest.get("batch_id") != batch_id:
        raise ResumeError("Batch manifest identity/ID mismatch")
    digest = hash_manifest(manifest)
    for old in state["batches"]:
        if old["batch_id"] == batch_id:
            if old["manifest_sha256"] == digest:
                return False
            raise ResumeError("Batch ID reused with different evidence")
    state["batches"].append({
        "batch_id": batch_id, "run_id": str(run_id),
        "manifest_sha256": digest, "complete": bool(manifest.get("complete")),
    })
    return True


def _validate_pair_ledger(state: dict[str, Any]) -> None:
    """Validate the persisted pair ledger before trusting counters or statistics."""
    pairs = state.get("pairs")
    batches = state.get("batches")
    quarantined = state.get("quarantined_pairs")
    if not isinstance(pairs, dict) or not isinstance(batches, list) or not isinstance(quarantined, dict):
        raise ResumeError("Malformed pair, batch, or quarantine ledger")
    batch_hashes = {}
    for batch in batches:
        if not isinstance(batch, dict):
            raise ResumeError("Malformed batch ledger entry")
        batch_id = batch.get("batch_id")
        digest = batch.get("manifest_sha256")
        if not isinstance(batch_id, str) or not batch_id or batch_id in batch_hashes:
            raise ResumeError("Missing or duplicate batch ID in batch ledger")
        _hex(digest, 64, "batch manifest SHA256")
        batch_hashes[batch_id] = digest

    seen_game_ids: set[int] = set()
    seen_fastchess_ids: set[tuple[str, int]] = set()
    ambiguous = set()
    for key, pair in pairs.items():
        try:
            pair_id = int(key)
        except (TypeError, ValueError) as exc:
            raise ResumeError(f"Invalid pair ledger key: {key!r}") from exc
        if str(pair_id) != key or not 1 <= pair_id <= 640 or not isinstance(pair, dict):
            raise ResumeError(f"Invalid pair ledger record: {key!r}")
        if pair.get("pair_id") != pair_id:
            raise ResumeError(f"Pair key/record ID mismatch for pair {pair_id}")
        status = pair.get("status")
        if status not in ("partial", "complete", "ambiguous"):
            raise ResumeError(f"Invalid status for pair {pair_id}")
        games = pair.get("games")
        if not isinstance(games, dict) or not set(games).issubset(COLORS):
            raise ResumeError(f"Malformed game legs for pair {pair_id}")
        if status == "complete" and set(games) != set(COLORS):
            raise ResumeError(f"Pair {pair_id} marked complete without both colors")
        if status == "partial" and set(games) == set(COLORS):
            raise ResumeError(f"Pair {pair_id} contains both games but is not complete")
        if status == "ambiguous":
            ambiguous.add(key)
        attempts = pair.get("attempts")
        if not isinstance(attempts, list):
            raise ResumeError(f"Pair {pair_id} attempts must be a list")
        opening = pair.get("opening_sha256")
        if games:
            _hex(opening, 64, f"pair {pair_id} opening SHA256")
            if opening != state["identity"]["opening_order"][pair_id - 1]:
                raise ResumeError(f"Pair {pair_id} opening differs from the pinned order")
        for color, game in games.items():
            if not isinstance(game, dict) or game.get("status") != "complete":
                raise ResumeError(f"Pair {pair_id} contains a non-complete result leg")
            expected_id = 2 * pair_id - 1 if color == "candidate_white" else 2 * pair_id
            if isinstance(game.get("game_id"), bool) or game.get("game_id") != expected_id:
                raise ResumeError(f"Pair {pair_id} has an incorrect canonical game ID")
            if expected_id in seen_game_ids:
                raise ResumeError(f"Duplicate canonical game ID {expected_id}")
            seen_game_ids.add(expected_id)
            if game.get("result") not in ("W", "D", "L"):
                raise ResumeError(f"Pair {pair_id} has an invalid Candidate result")
            batch_id = game.get("batch_id")
            if not isinstance(batch_id, str) or batch_id not in batch_hashes:
                raise ResumeError(f"Pair {pair_id} references an unregistered batch")
            local_id = game.get("fastchess_game_id")
            if isinstance(local_id, bool) or not isinstance(local_id, int) or local_id < 1:
                raise ResumeError(f"Pair {pair_id} has an invalid Fastchess game ID")
            local_key = (batch_id, local_id)
            if local_key in seen_fastchess_ids:
                raise ResumeError(f"Duplicate batch-local Fastchess game ID {local_key}")
            seen_fastchess_ids.add(local_key)
            evidence = game.get("evidence")
            if not isinstance(evidence, dict):
                raise ResumeError(f"Pair {pair_id} game lacks evidence hashes")
            for field in ("pgn_sha256", "events_sha256", "manifest_sha256"):
                _hex(evidence.get(field), 64, f"pair {pair_id} {field}")
            if evidence["manifest_sha256"] != batch_hashes[batch_id]:
                raise ResumeError(f"Pair {pair_id} evidence manifest does not match its batch ledger")
    if set(quarantined) != ambiguous:
        raise ResumeError("Quarantine ledger does not match ambiguous pair records")
    ordered_ids = sorted(int(key) for key in pairs)
    for expected, pair_id in enumerate(ordered_ids, start=1):
        if pair_id != expected:
            raise ResumeError(f"Pair ledger has a gap before pair {pair_id}")
    if ordered_ids:
        partial_ids = [
            pair_id for pair_id in ordered_ids
            if pairs[str(pair_id)].get("status") in ("partial", "ambiguous")
        ]
        if partial_ids and partial_ids != [ordered_ids[-1]]:
            raise ResumeError("An incomplete or ambiguous pair is not the final recorded pair")


def _refresh_pair_counters(state: dict[str, Any]) -> None:
    complete = sorted(
        int(key) for key, pair in state.get("pairs", {}).items()
        if isinstance(pair, dict) and pair.get("status") == "complete"
    )
    state["completed_pairs"] = len(complete)
    state["last_completed_pair_id"] = complete[-1] if complete else None


def record_pair_attempt(
    state: dict[str, Any], pair_id: int, opening_sha: str, color: str,
    batch_id: str, status: str, *, fastchess_game_id: int | None = None,
    reason: str | None = None,
) -> bool:
    """Record an attempted/aborted game without making it a statistical result."""
    if isinstance(pair_id, bool) or not isinstance(pair_id, int) or not 1 <= pair_id <= 640:
        raise ResumeError("Pair ID must be in [1, 640]")
    _hex(opening_sha, 64, "opening SHA256")
    if opening_sha != state["identity"]["opening_order"][pair_id - 1]:
        raise ResumeError("Attempt opening differs from the pinned Fastchess order")
    if color not in COLORS or not isinstance(batch_id, str) or not batch_id:
        raise ResumeError("Attempt must identify a candidate color and batch")
    if status not in ("started", "aborted", "not_finished", "rejected"):
        raise ResumeError("Unknown pair-attempt status")
    if fastchess_game_id is not None and (
        isinstance(fastchess_game_id, bool) or not isinstance(fastchess_game_id, int) or fastchess_game_id < 1
    ):
        raise ResumeError("Attempt Fastchess game ID must be a positive integer")
    if reason is not None and not isinstance(reason, str):
        raise ResumeError("Attempt reason must be a string or null")
    key = str(pair_id)
    pair = state["pairs"].setdefault(key, {
        "pair_id": pair_id, "opening_sha256": opening_sha,
        "games": {}, "status": "partial", "attempts": [],
    })
    if pair.get("status") in ("complete", "ambiguous"):
        raise ResumeError(f"Pair {pair_id} is complete or quarantined")
    if pair.get("opening_sha256") != opening_sha:
        raise ResumeError(f"Pair {pair_id} opening identity changed")
    attempt = {
        "batch_id": batch_id, "color": color, "status": status,
        "fastchess_game_id": fastchess_game_id, "reason": reason,
    }
    if attempt in pair["attempts"]:
        return False
    pair["attempts"].append(attempt)
    return True


def record_pair_game(state: dict[str, Any], pair_id: int, opening_sha: str, color: str, game: dict[str, Any]) -> bool:
    if isinstance(pair_id, bool) or not isinstance(pair_id, int) or not 1 <= pair_id <= 640:
        raise ResumeError("Pair ID must be in [1, 640]")
    _hex(opening_sha, 64, "opening SHA256")
    if opening_sha != state["identity"]["opening_order"][pair_id - 1]:
        raise ResumeError(f"Pair {pair_id} opening differs from the pinned Fastchess randomized order")
    if color not in COLORS or not isinstance(game, dict) or game.get("status") != "complete":
        raise ResumeError("Only a complete, validated game leg with a known candidate color can be recorded")
    if game.get("result") not in ("W", "D", "L"):
        raise ResumeError("Game result must be candidate-perspective W/D/L")
    gid = game.get("game_id")
    expected_gid = 2 * pair_id - 1 if color == "candidate_white" else 2 * pair_id
    if isinstance(gid, bool) or not isinstance(gid, int) or gid != expected_gid:
        raise ResumeError(f"Canonical pair game ID must be {expected_gid} for {color}")
    batch_id = game.get("batch_id")
    if not isinstance(batch_id, str) or not batch_id.strip():
        raise ResumeError("Completed game must identify its immutable batch")
    fastchess_game_id = game.get("fastchess_game_id")
    if isinstance(fastchess_game_id, bool) or not isinstance(fastchess_game_id, int) or fastchess_game_id < 1:
        raise ResumeError("Completed game must preserve its batch-local Fastchess game ID")
    evidence = game.get("evidence")
    if not isinstance(evidence, dict):
        raise ResumeError("Completed game lacks evidence hashes")
    _hex(evidence.get("pgn_sha256"), 64, "game PGN SHA256")
    _hex(evidence.get("events_sha256"), 64, "game events SHA256")
    _hex(evidence.get("manifest_sha256"), 64, "game batch manifest SHA256")

    key = str(pair_id)
    pair = state["pairs"].setdefault(key, {
        "pair_id": pair_id, "opening_sha256": opening_sha,
        "games": {}, "status": "partial", "attempts": [],
    })
    if pair.get("status") == "ambiguous" or pair.get("opening_sha256") != opening_sha:
        raise ResumeError(f"Pair {pair_id} is quarantined or its opening identity changed")
    for other_key, other in state["pairs"].items():
        for other_color, other_game in other.get("games", {}).items():
            if other_game.get("game_id") == gid:
                if other_key == key and other_color == color and other_game == game:
                    return False
                raise ResumeError(f"Duplicate Fastchess game ID {gid}")
    if color in pair["games"]:
        if pair["games"][color] == game:
            return False
        raise ResumeError(f"Conflicting duplicate result for pair {pair_id}/{color}")
    pair["games"][color] = copy.deepcopy(game)
    pair["status"] = "complete" if set(pair["games"]) == set(COLORS) else "partial"
    _refresh_pair_counters(state)
    return True


def import_verified_batch(
    state: dict[str, Any], batch_dir: Path, batch_id: str, run_id: str,
    game_legs: list[dict[str, Any]],
) -> dict[str, Any]:
    """Import validated actual Fastchess legs only after the raw batch Manifest verifies."""
    manifest = verify_batch_manifest(batch_dir, state["experiment_id"])
    if manifest.get("batch_id") != batch_id:
        raise ResumeError("Imported batch ID does not match its Manifest")
    manifest_digest = hash_manifest(manifest)
    if not register_batch(state, batch_id, manifest, run_id):
        registered = next(item for item in state["batches"] if item["batch_id"] == batch_id)
        if registered["manifest_sha256"] != manifest_digest:
            raise ResumeError("Idempotent batch registration conflict")
    files = manifest["files"]
    for leg in game_legs:
        evidence = {
            "pgn_sha256": files["games.pgn"]["sha256"],
            "events_sha256": files["events.ndjson"]["sha256"],
            "manifest_sha256": manifest_digest,
        }
        game = {
            "status": "complete",
            "game_id": leg["canonical_game_id"],
            "fastchess_game_id": leg["fastchess_game_id"],
            "batch_id": batch_id,
            "result": leg["candidate_result"],
            "evidence": evidence,
        }
        record_pair_game(
            state, leg["pair_id"], leg["opening_sha256"], leg["candidate_color"], game
        )
    _refresh_pair_counters(state)
    _validate_pair_ledger(state)
    return manifest


def quarantine_pair(state: dict[str, Any], pair_id: int, reason: str, evidence_refs: list[str] | None = None) -> None:
    if not isinstance(reason, str) or not reason.strip():
        raise ResumeError("Quarantine reason is required")
    key = str(pair_id)
    pair = state["pairs"].setdefault(key, {
        "pair_id": pair_id, "opening_sha256": None, "games": {},
        "status": "ambiguous", "attempts": [],
    })
    pair["status"] = "ambiguous"
    state["quarantined_pairs"][key] = {"reason": reason, "evidence_refs": list(evidence_refs or [])}
    _refresh_pair_counters(state)


def _itp(function, left: float, right: float, f_left: float, f_right: float) -> float:
    if f_left > 0:
        left, right, f_left, f_right = right, left, f_right, f_left
    if not f_left < 0 < f_right:
        raise ResumeError("Fastchess logistic MLE root is not bracketed")
    eps, k1, k2, n0 = 1e-3, 0.1, 2.0, 0.99
    nmax = math.ceil(math.log2(abs(right-left)/(2*eps))) + n0
    iteration = 0
    while abs(right-left) > 2*eps:
        half = (left+right)/2
        radius = eps * (2.0 ** (nmax-iteration)) - (right-left)/2
        delta = k1 * (right-left) ** k2
        xf = (f_right*left-f_left*right)/(f_right-f_left)
        sigma = (half-xf)/abs(half-xf)
        xt = xf+sigma*delta if delta <= abs(half-xf) else half
        x = xt if abs(xt-half) <= radius else half-sigma*radius
        fx = function(x)
        if fx == 0:
            left = right = x
        elif math.copysign(1.0, fx) < 0:
            left, f_left = x, fx
        else:
            right, f_right = x, fx
        iteration += 1
        if iteration > 256:
            raise ResumeError("Fastchess ITP iteration limit exceeded")
    return (left+right)/2


def _logistic_mle(probabilities: list[float], target: float) -> list[float]:
    scores = (0.0, 0.25, 0.5, 0.75, 1.0)
    def derivative(theta: float) -> float:
        return sum(p*(s-target)/(1+theta*(s-target)) for s,p in zip(scores, probabilities))
    theta = _itp(derivative, -1/(scores[-1]-target), -1/(scores[0]-target), math.inf, -math.inf)
    return [p/(1+theta*(s-target)) for s,p in zip(scores, probabilities)]


def pentanomial_llr(counts: dict[str, int], *, elo0: float = 0.0, elo1: float = 2.0,
                    alpha: float = 0.05, beta: float = 0.05) -> dict[str, Any]:
    if set(counts) != set(BINS) or any(
        isinstance(counts[k], bool) or not isinstance(counts[k], int) or counts[k] < 0 for k in BINS
    ):
        raise ResumeError("Invalid pentanomial counts")
    if not elo0 < elo1 or not (0 < alpha < 1 and 0 < beta < 1 and alpha+beta < 1):
        raise ResumeError("Invalid SPRT parameters")
    # Match Fastchess regularize(int): each zero bin becomes precisely 1e-3.
    effective = [float(counts[k]) if counts[k] else 1e-3 for k in BINS]
    total = sum(effective)
    probs = [v/total for v in effective]
    s0 = 1/(1+10**(-elo0/400))
    s1 = 1/(1+10**(-elo1/400))
    p0, p1 = _logistic_mle(probs, s0), _logistic_mle(probs, s1)
    llr = total*sum(p*(math.log(b)-math.log(a)) for p,a,b in zip(probs,p0,p1))
    lower, upper = math.log(beta/(1-alpha)), math.log((1-beta)/alpha)
    decision = "h0_accepted" if llr <= lower else "h1_accepted" if llr >= upper else "inconclusive"
    return {
        "effective_counts": effective, "log_likelihood": llr,
        "log_likelihood_hex": llr.hex(), "lower_bound": lower,
        "upper_bound": upper, "decision": decision,
    }


def aggregate_pairs(state: dict[str, Any]) -> dict[str, Any]:
    if state.get("quarantined_pairs"):
        raise ResumeError("A quarantined pair blocks cumulative statistics")
    pairs = sorted(((int(k), v) for k,v in state.get("pairs", {}).items()), key=lambda x:x[0])
    complete = []
    expected = 1
    for pair_id, pair in pairs:
        if pair_id != expected:
            raise ResumeError(f"Pair ledger has a gap before pair {pair_id}")
        if pair.get("status") == "ambiguous":
            raise ResumeError(f"Pair {pair_id} is ambiguous")
        if pair.get("status") == "partial":
            if pair_id != pairs[-1][0]:
                raise ResumeError("Later pairs exist after an incomplete pair")
            break
        if pair.get("status") != "complete" or set(pair.get("games", {})) != set(COLORS):
            raise ResumeError(f"Pair {pair_id} has malformed completion state")
        games = pair["games"]
        if games[COLORS[0]]["game_id"] == games[COLORS[1]]["game_id"]:
            raise ResumeError(f"Pair {pair_id} duplicates a game ID")
        complete.append((pair_id, pair))
        expected += 1

    counts = {k:0 for k in BINS}
    wdl = {"wins":0,"draws":0,"losses":0}
    color_wdl = {"white":{"wins":0,"draws":0,"losses":0},"black":{"wins":0,"draws":0,"losses":0}}
    bins = {
        ("L","L"):"LL", ("L","D"):"LD", ("D","L"):"LD",
        ("L","W"):"WL_DD", ("W","L"):"WL_DD", ("D","D"):"WL_DD",
        ("D","W"):"WD", ("W","D"):"WD", ("W","W"):"WW",
    }
    points = {"W":1.0,"D":0.5,"L":0.0}
    results = []
    sprt = pentanomial_llr(counts)
    stopping_pair = None
    for pair_id, pair in complete:
        white = pair["games"]["candidate_white"]["result"]
        black = pair["games"]["candidate_black"]["result"]
        penta_bin = bins[(white,black)]
        counts[penta_bin] += 1
        for color, outcome in (("white",white),("black",black)):
            key = {"W":"wins","D":"draws","L":"losses"}[outcome]
            wdl[key] += 1
            color_wdl[color][key] += 1
        sprt = pentanomial_llr(counts)
        results.append({
            "pair_id":pair_id,"candidate_white":white,"candidate_black":black,
            "pentanomial_bin":penta_bin,
            "candidate_pair_score":(points[white]+points[black])/2,
            "llr_hex_after_pair":sprt["log_likelihood_hex"],
            "decision_after_pair":sprt["decision"],
        })
        if sprt["decision"] != "inconclusive":
            stopping_pair = pair_id
            if pair_id != complete[-1][0]:
                raise ResumeError("Pairs exist after the first SPRT boundary was crossed")
            break

    n = len(results)
    finish_reason = (
        "sprt_h0" if sprt["decision"] == "h0_accepted" else
        "sprt_h1" if sprt["decision"] == "h1_accepted" else
        "completed" if n == 640 else "paused"
    )
    games = 2*n
    score_points = wdl["wins"]+0.5*wdl["draws"]
    return {
        "completed_pairs":n,"games":games,"candidate_game_wdl":wdl,
        "candidate_color_wdl":color_wdl,"pentanomial_counts":counts,
        "pair_results":results,"log_likelihood":sprt["log_likelihood"],
        "log_likelihood_hex":sprt["log_likelihood_hex"],
        "lower_bound":sprt["lower_bound"],"upper_bound":sprt["upper_bound"],
        "decision":sprt["decision"],"stopping_pair":stopping_pair,
        "finish_reason":finish_reason,
        "candidate_game_score_pct":100*score_points/games if games else None,
    }


def make_fastchess_stats_config(template: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    """Rebuild Fastchess stats exactly in the first configured engine's perspective.

    The runner configures Candidate first. Fastchess saveJson() iterates configured
    engines in order and stores getStats(first, second), which is Candidate-oriented.
    """
    result = copy.deepcopy(template)
    summary = aggregate_pairs(state)
    bins = summary["pentanomial_counts"]
    wdl = summary["candidate_game_wdl"]
    pairs = summary["pair_results"]

    # Fastchess Stats fields are the six distinct outcomes; the LLR combines
    # penta_WL + penta_DD into its middle (0.5) category.
    candidate_wl = sum(
        1 for pair in pairs
        if {pair["candidate_white"], pair["candidate_black"]} == {"W", "L"}
    )
    candidate_dd = sum(
        1 for pair in pairs
        if pair["candidate_white"] == "D" and pair["candidate_black"] == "D"
    )
    key = "PyChess-candidate vs PyChess-baseline"
    result["stats"] = {
        key: {
            "wins": wdl["wins"],
            "losses": wdl["losses"],
            "draws": wdl["draws"],
            "penta_WW": bins["WW"],
            "penta_WD": bins["WD"],
            "penta_WL": candidate_wl,
            "penta_DD": candidate_dd,
            "penta_LD": bins["LD"],
            "penta_LL": bins["LL"],
        }
    }
    return result
