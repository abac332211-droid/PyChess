#!/usr/bin/env python3
"""Recover already-finished SEARCH-61 Fastchess games without replaying them."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import benchmark_engine_ab as bench


def _recovery_opening_matches(start_fen: str, source_epd: str) -> bool:
    """Compare recovery positions under the same legal en-passant identity policy."""
    return orches._canonical_opening_fen(start_fen) == orches._canonical_opening_fen(source_epd)
from tools import search61_multibatch_orchestrator as orches
from tools import search61_resume_runner as resume
from tools.search61_resource_policy import ResourcePolicyError, validate_fastchess_config

BATCH_ID = "batch-0003-0012"
EXPECTED_PAIRS = list(range(3, 13))
EXPECTED_GAMES = list(range(5, 25))
STATS_KEY = "PyChess-candidate vs PyChess-baseline"
COMPARE_FIELDS = (
    "completed_pairs", "games", "candidate_game_wdl", "candidate_color_wdl",
    "pentanomial_counts", "log_likelihood_hex", "lower_bound", "upper_bound", "decision",
)


def _json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise resume.ResumeError(f"Expected JSON object: {path}")
    return value


def _same_file(path: Path, digest: str, size: int, label: str) -> None:
    if not path.is_file() or path.stat().st_size != size or resume.file_sha256(path) != digest:
        raise resume.ResumeError(f"Preserved source evidence differs: {label}")


def _assert_fastchess_config(config: dict[str, Any], identity: dict[str, Any], rounds: int) -> None:
    try:
        validate_fastchess_config(config, "fixed_nodes")
    except ResourcePolicyError as exc:
        raise resume.ResumeError(str(exc)) from exc
    if config.get("rounds") != rounds or config.get("games") != 2:
        raise resume.ResumeError("Recovered Fastchess batch has changed round/game counts")
    if config.get("seed") != identity["opening_seed"]:
        raise resume.ResumeError("Recovered Fastchess batch has a changed seed")
    opening = config.get("opening", {})
    if (
        opening.get("start") != 1 or opening.get("order") != 0
        or opening.get("format") != 0 or not str(opening.get("file", "")).endswith("openings.epd")
    ):
        raise resume.ResumeError("Recovered Fastchess opening order/start/format was changed")
    sprt = config.get("sprt", {})
    if sprt != {"alpha": 0.05, "beta": 0.05, "elo0": 0.0, "elo1": 2.0, "enabled": True, "model": "logistic"}:
        raise resume.ResumeError("Recovered Fastchess SPRT assumptions were changed")
    engines = config.get("engines")
    if not isinstance(engines, list) or len(engines) != 2:
        raise resume.ResumeError("Recovered Fastchess config does not contain exactly two engines")
    by_name = {engine.get("name"): engine for engine in engines}
    if set(by_name) != {"PyChess-candidate", "PyChess-baseline"}:
        raise resume.ResumeError("Recovered Fastchess engine identities changed")
    for name, engine in by_name.items():
        limit = engine.get("limit", {})
        options = engine.get("options", [])
        option_map = {str(item[0]): str(item[1]) for item in options if isinstance(item, list) and len(item) == 2}
        if (
            limit.get("nodes") != 100000
            or "tc" in limit
            or option_map != {"Hash": "32", "OwnBook": "false", "Threads": "1"}
        ):
            raise resume.ResumeError(f"Fixed Nodes must use a nodes-only resource limit for {name}")
    if config.get("concurrency") != 1 or config.get("report_penta") is not True:
        raise resume.ResumeError("Fastchess concurrency/pentanomial reporting differs from pinned protocol")


def recover(
    *, root: Path, failed_root: Path, failed_run_id: str, expected_start_pair: int = 13
) -> dict[str, Any]:
    root = root.resolve()
    failed_root = failed_root.resolve()
    resume.verify_artifact_manifest(root)

    marker = _json(failed_root / "multi-batch-failure.json")
    if marker.get("run_id") != str(failed_run_id):
        raise resume.ResumeError("Failure Artifact run identity does not match the requested recovery")
    if marker.get("error") != "Game 21 did not use pinned opening at pair 11":
        raise resume.ResumeError("Failure Artifact is not the known non-capturable-EP validator case")

    # The failed run copied this successful predecessor before Fastchess started.
    # Prove those bytes are unchanged before importing any new evidence.
    prior_manifest = _json(failed_root / resume.ARTIFACT_MANIFEST)
    for name, record in prior_manifest.get("files", {}).items():
        _same_file(failed_root / name, record["sha256"], record["size"], f"failed/{name}")
        _same_file(root / name, record["sha256"], record["size"], f"predecessor/{name}")
    before_state_bytes = (root / "state.json").read_bytes()
    before_chain_bytes = (root / "events.chain.ndjson").read_bytes()
    if (failed_root / "state.json").read_bytes() != before_state_bytes:
        raise resume.ResumeError("Failed run mutated the durable snapshot before validation")
    if (failed_root / "events.chain.ndjson").read_bytes() != before_chain_bytes:
        raise resume.ResumeError("Failed run mutated the durable event chain before validation")

    state_path = root / "state.json"
    chain_path = root / "events.chain.ndjson"
    state_raw = _json(state_path)
    identity = state_raw.get("identity")
    if not isinstance(identity, dict) or identity.get("mode") != "fixed_nodes":
        raise resume.ResumeError("Predecessor does not contain the pinned Fixed Nodes SEARCH-61 identity")
    if (
        identity.get("baseline_sha") != resume.BASELINE_SHA
        or identity.get("candidate_sha") != resume.CANDIDATE_SHA
        or identity.get("protocol") != resume.PROTOCOL
        or identity.get("shared_uci_sha256") != "546a35671b81cef33eaf032497519f42af4bbf4308f6610628b176347bfa5492"
        or identity.get("baseline_uci_blob_sha") != "7f3527d40b96c2db0ba6a9f7374437670a1e2a14"
        or identity.get("candidate_uci_blob_sha") != "7f3527d40b96c2db0ba6a9f7374437670a1e2a14"
        or identity.get("fastchess_binary_sha256") != "091bf93dcf08e15d14b77bc2374d0a423982b32200e8add69f17bace3a34b31f"
    ):
        raise resume.ResumeError("Baseline/Candidate/Overlay/Fastchess identity differs from SEARCH-61 pins")
    if (
        orches._canonical_opening_fen(
            "rnbq1rk1/ppp2ppp/4pn2/3p4/1bPP4/2NBP3/PP3PPP/R1BQK1NR w KQ d6"
        ).split()[:4][-1] != "-"
    ):
        raise resume.ResumeError("Non-capturable EPD EP canonicalization self-test failed")
    capturable_ep = orches._canonical_opening_fen(
        "rnbq1rk1/ppp2ppp/4pn2/2Pp4/1bPP4/2NBP3/PP3PPP/R1BQK1NR w KQ d6"
    ).split()[:4][-1]
    if capturable_ep != "d6":
        raise resume.ResumeError("Capturable EP square was incorrectly normalized")
    state = resume.load_state(state_path, identity)
    resume.verify_event_chain(chain_path, state)
    before = resume.aggregate_pairs(state)
    if before["completed_pairs"] != 2 or sorted(int(k) for k in state["pairs"]) != [1, 2]:
        raise resume.ResumeError("Expected the accepted predecessor state to contain exactly pairs 1 and 2")
    before_pairs = copy.deepcopy(state["pairs"])

    raw_batch = failed_root / "batches" / BATCH_ID
    if not raw_batch.is_dir():
        raise resume.ResumeError("Failed Artifact is missing the complete raw Fastchess batch")
    raw_names = {
        "command.json", "config.input.json", "config.output.json", "events.ndjson",
        "fastchess.log", "games.pgn", "stderr.txt", "stdout.txt",
    }
    actual_names = {p.name for p in raw_batch.iterdir() if p.is_file()}
    if actual_names != raw_names:
        raise resume.ResumeError(f"Unexpected raw batch file inventory: {sorted(actual_names)}")
    target_batch = root / "batches" / BATCH_ID
    if target_batch.exists():
        raise resume.ResumeError("Refusing to overwrite a batch already registered in predecessor state")
    shutil.copytree(raw_batch, target_batch)

    opening_lines = [
        line.strip() for line in (root / "openings.epd").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if len(opening_lines) != identity["opening_count"]:
        raise resume.ResumeError("Pinned EPD suite size changed")
    config_in = _json(target_batch / "config.input.json")
    config_out = _json(target_batch / "config.output.json")
    _assert_fastchess_config(config_in, identity, rounds=12)
    if config_in.get("stats") != resume.make_fastchess_stats_config(config_in, state)["stats"]:
        raise resume.ResumeError("Fastchess resumed from stale predecessor statistics")
    log = (target_batch / "fastchess.log").read_text(encoding="utf-8", errors="replace")
    if (
        identity["fastchess_version"] not in log
        or "Resuming from 4 games" not in log
        or "Offsetting the opening book by 2 openings" not in log
        or "Finished match" not in log
        or "No info line available to extract score" in log
    ):
        raise resume.ResumeError("Fastchess raw log does not prove the expected clean resumed batch")
    if (target_batch / "stderr.txt").stat().st_size != 0:
        raise resume.ResumeError("Fastchess wrote stderr during the completed batch")

    original_order = resume.fastchess_opening_order(opening_lines, resume.OPENING_SEED)
    original_order_hashes = [
        resume.sha256_bytes(" ".join(line.split()[:4]).encode("utf-8"))
        for line in original_order
    ]
    if original_order_hashes != identity["opening_order"]:
        raise resume.ResumeError("Rebuilt EPD order differs from the pinned experiment identity")

    # Install the exact non-capturable-EP normalization adapter and parse the
    # original PGN+NDJSON; no engine process is started and no game is replayed.
    orches._install_epd_normalized_fastchess_parser(opening_lines)
    parsed = resume.parse_fastchess_batch(target_batch, identity)
    if (
        parsed["started_games"] != 20
        or parsed["finished_games"] != 20
        or parsed["aborted_games"] != 0
        or parsed["attempts"]
        or len(parsed["legs"]) != 20
    ):
        raise resume.ResumeError("Recovered Fastchess batch is not exactly twenty complete games")

    game_ids = sorted(leg["fastchess_game_id"] for leg in parsed["legs"])
    canonical_ids = sorted(leg["canonical_game_id"] for leg in parsed["legs"])
    pair_ids = sorted({leg["pair_id"] for leg in parsed["legs"]})
    if game_ids != EXPECTED_GAMES or canonical_ids != EXPECTED_GAMES or pair_ids != EXPECTED_PAIRS:
        raise resume.ResumeError("Recovered Fastchess game/pair IDs contain a gap or duplicate")
    normalized_by_pair: dict[int, str] = {}
    color_order: dict[int, list[str]] = {}
    for item in parsed.get("leg_summaries", []):
        pair_id = item["pair_id"]
        observed = orches._canonical_opening_fen(item["start_fen"])
        expected = orches._canonical_opening_fen(original_order[pair_id - 1])
        if not _recovery_opening_matches(item["start_fen"], original_order[pair_id - 1]):
            raise resume.ResumeError(f"Opening mismatch after strict EP normalization at pair {pair_id}")
        if pair_id in normalized_by_pair and normalized_by_pair[pair_id] != observed:
            raise resume.ResumeError(f"Candidate color games used different openings at pair {pair_id}")
        normalized_by_pair[pair_id] = observed
        color_order.setdefault(pair_id, []).append(item["candidate_color"])
    for pair_id in EXPECTED_PAIRS:
        if color_order.get(pair_id) != ["candidate_white", "candidate_black"]:
            raise resume.ResumeError(f"Pair {pair_id} does not contain exactly White then Black")

    # Import the already-finished raw results with the original, not normalized,
    # opening identity hashes. The only accepted text difference is ep-square '-'.
    for leg in parsed["legs"]:
        leg["opening_sha256"] = identity["opening_order"][leg["pair_id"] - 1]
    parsed["opening_verification"] = {
        "method": "exact EPD first-three-fields plus non-capturable-EP canonicalization",
        "fen_ep_canonicalizations": parsed.get("fen_ep_canonicalizations", []),
        "all_other_fen_fields_exact": True,
        "all_pairs_have_one_candidate_white_and_one_candidate_black": True,
        "pairs": pair_ids,
    }

    # Cross-check PGN GameIds against the raw Fastchess NDJSON independently.
    pgn_games, pgn_errors = bench._parse_uci_pgn_file(target_batch / "games.pgn")
    if pgn_errors or sorted(pgn_games) != EXPECTED_GAMES:
        raise resume.ResumeError(f"Recovered PGN is invalid or incomplete: {pgn_errors}")
    events = resume._read_event_lines(target_batch / "events.ndjson")
    started = {event["game"] for event in events if event["event"] == "game_started"}
    finished = {event["game"] for event in events if event["event"] == "game_finished"}
    if started != set(EXPECTED_GAMES) or finished != set(EXPECTED_GAMES):
        raise resume.ResumeError("PGN and Fastchess NDJSON do not identify the same twenty games")

    batch_manifest = resume._batch_commit(
        state, target_batch, BATCH_ID, str(failed_run_id), parsed
    )
    resume._record_batch_event(state, chain_path, state_path, BATCH_ID, batch_manifest)
    for key, old_pair in before_pairs.items():
        if state["pairs"].get(key) != old_pair:
            raise resume.ResumeError(f"Recovered batch changed or replayed a prior pair: {key}")
    after = resume.aggregate_pairs(state)
    if after["completed_pairs"] != 12 or after["games"] != 24:
        raise resume.ResumeError("Reconciled ledger did not advance exactly from 2 to 12 pairs")

    expected_output = resume.make_fastchess_stats_config(config_out, state)
    if resume._stats_projection(config_out.get("stats", {}).get(STATS_KEY)) != resume._stats_projection(
        expected_output.get("stats", {}).get(STATS_KEY)
    ):
        raise resume.ResumeError("Fastchess config.output.json differs from reconstructed pair-ledger stats")
    reconciled = orches._validate_persisted_batches(root, state)
    continuous = orches._continuous_summary_from_raw_legs(reconciled.pop("raw_leg_records"))
    if any(continuous[field] != after[field] for field in COMPARE_FIELDS):
        raise resume.ResumeError("Recovered continuous raw-results summary differs from segmented durable ledger")
    next_plan = resume.plan_next_batch(state, batch_pairs=10)
    if next_plan is None or next_plan["start_pair"] != expected_start_pair:
        raise resume.ResumeError(f"Next durable pair does not match the requested start: {next_plan}")

    report = {
        "recovery_run_id": str(failed_run_id),
        "recovered_from_failed_workflow_without_replaying": True,
        "failed_workflow_error": marker["error"],
        "raw_fastchess_games_imported": 20,
        "fastchess_game_ids": game_ids,
        "canonical_game_ids": canonical_ids,
        "recovered_pairs": pair_ids,
        "completed_pairs_before": before["completed_pairs"],
        "completed_pairs_after": after["completed_pairs"],
        "all_prior_pair_records_unchanged": True,
        "all_prior_evidence_bytes_unchanged": True,
        "opening_verification": parsed["opening_verification"],
        "raw_evidence_reconciliation": reconciled,
        "continuous_vs_segmented_equal": True,
        "continuous_summary": continuous,
        "segmented_summary": after,
        "config_output_stats_equal_reconstructed": True,
        "fastchess_config_output_stats": config_out.get("stats", {}).get(STATS_KEY),
        "reconstructed_stats": expected_output.get("stats", {}).get(STATS_KEY),
        "next_batch_plan": next_plan,
        "no_strength_or_elo_claim": True,
    }
    resume._json_write(root / "multi-batch-recovery-report.json", report)
    resume.write_artifact_manifest(root)
    resume.verify_artifact_manifest(root)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--failed-root", type=Path, required=True)
    parser.add_argument("--failed-run-id", required=True)
    parser.add_argument("--expected-start-pair", type=int, default=13)
    args = parser.parse_args()
    try:
        report = recover(
            root=args.root, failed_root=args.failed_root,
            failed_run_id=args.failed_run_id,
            expected_start_pair=args.expected_start_pair,
        )
        print(json.dumps(report, sort_keys=True, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, resume.ResumeError) as exc:
        print(f"SEARCH-61 completed-game recovery failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    import sys
    raise SystemExit(main())
