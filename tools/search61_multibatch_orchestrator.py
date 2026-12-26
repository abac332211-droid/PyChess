#!/usr/bin/env python3
"""Run one real SEARCH-61 batch from the durable ledger and verify cross-run continuity."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import subprocess
import sys
import tempfile
from collections import Counter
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
    PROTOCOL,
    aggregate_pairs,
    build_experiment_identity,
    file_sha256,
    load_state,
    make_fastchess_stats_config,
    pentanomial_llr,
    verify_event_chain,
)

PROTECTED_HARNESS_PATHS = (
    "tools/benchmark_engine_ab.py",
    "tools/benchmark_engine_ab_resume.py",
    "tools/search61_resume_runner.py",
    "pychess_engine/uci.py",
)
BINS = ("WW", "WD", "WL_DD", "LD", "LL")


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout.strip()


def _json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise resume.ResumeError(f"Expected JSON object: {path}")
    return value


def _same_file(path: Path, expected: str, label: str) -> None:
    actual = file_sha256(path)
    if actual != expected:
        raise resume.ResumeError(f"{label} changed: {actual} != {expected}")


def _canonical_opening_fen(epd_line: str) -> str:
    """Normalize only an EPD en-passant target that has no adjacent capturer.

    Fastchess's chess::Board::fen() omits a non-capturable EPD EP square. The
    first three FEN fields must remain byte-identical; an EP square is removed
    only when no pawn of the side to move is adjacent on the capture rank.
    """
    fields = epd_line.split()[:4]
    if len(fields) != 4:
        raise resume.ResumeError("Pinned opening is not a four-field EPD/FEN")
    ep = fields[3]
    if ep == "-":
        return " ".join(fields)
    if len(ep) != 2 or ep[0] not in "abcdefgh" or ep[1] not in "36":
        raise resume.ResumeError(f"Invalid EPD en-passant square: {ep!r}")
    side = fields[1]
    if side not in ("w", "b") or (side == "w" and ep[1] != "6") or (side == "b" and ep[1] != "3"):
        raise resume.ResumeError(f"EP square is inconsistent with side to move: {ep!r} {side!r}")

    rows = fields[0].split("/")
    if len(rows) != 8:
        raise resume.ResumeError("Opening FEN has an invalid board rank count")
    target_file = ord(ep[0]) - ord("a")
    target_rank = int(ep[1])
    capturer_rank = target_rank - 1 if side == "w" else target_rank + 1
    row = rows[8 - capturer_rank]
    expanded: list[str] = []
    for char in row:
        if char.isdigit():
            expanded.extend([""] * int(char))
        else:
            expanded.append(char)
    if len(expanded) != 8:
        raise resume.ResumeError("Opening FEN has an invalid rank encoding")
    pawn = "P" if side == "w" else "p"
    adjacent_files = (target_file - 1, target_file + 1)
    can_capture = any(
        0 <= file_index < 8 and expanded[file_index] == pawn
        for file_index in adjacent_files
    )
    if not can_capture:
        fields[3] = "-"
    return " ".join(fields)


def _install_epd_normalized_fastchess_parser(opening_lines: list[str]) -> None:
    """Install an exact-position parser adapter without changing the pinned harness.

    All 4 EPD fields remain pinned except the non-capturable EP normalization
    above. The original parser is still used for PGN/NDJSON/event/result checks.
    """
    order_lines = resume.fastchess_opening_order(opening_lines, resume.OPENING_SEED)
    original_hashes = [
        resume.sha256_bytes(" ".join(line.split()[:4]).encode("utf-8"))
        for line in order_lines
    ]
    normalized_lines = [_canonical_opening_fen(line) for line in order_lines]
    normalized_hashes = [
        resume.sha256_bytes(line.encode("utf-8")) for line in normalized_lines
    ]
    original_parser = resume.parse_fastchess_batch

    def parse_with_ep_normalization(batch_dir, identity, **kwargs):
        if identity.get("opening_order") != original_hashes:
            raise resume.ResumeError("Parser adapter identity differs from the pinned EPD order")
        normalized_identity = dict(identity)
        normalized_identity["opening_order"] = normalized_hashes
        parsed = original_parser(batch_dir, normalized_identity, **kwargs)
        summaries = {
            (item["pair_id"], item["candidate_color"]): item
            for item in parsed.get("leg_summaries", [])
        }
        normalized_pairs = []
        for leg in parsed.get("legs", []):
            pair_id = leg["pair_id"]
            color = leg["candidate_color"]
            summary = summaries.get((pair_id, color))
            if summary is None:
                raise resume.ResumeError(f"Fastchess leg has no start-FEN summary: {pair_id}/{color}")
            observed = " ".join(summary["start_fen"].split()[:4])
            expected_normalized = normalized_lines[pair_id - 1]
            if observed != expected_normalized:
                raise resume.ResumeError(
                    f"Fastchess opening position differs beyond a non-capturable EP normalization: "
                    f"pair={pair_id} observed={observed!r} expected={expected_normalized!r}"
                )
            original = " ".join(order_lines[pair_id - 1].split()[:4])
            if original != expected_normalized:
                normalized_pairs.append({
                    "pair_id": pair_id,
                    "candidate_color": color,
                    "original_ep": original.split()[3],
                    "fastchess_ep": observed.split()[3],
                    "position_identity": "same board/turn/castling; non-capturable EP omitted",
                })
            # Durable ledger always retains the original, unnormalized EPD hash.
            leg["opening_sha256"] = original_hashes[pair_id - 1]
        parsed["fen_ep_canonicalizations"] = normalized_pairs
        return parsed

    resume.parse_fastchess_batch = parse_with_ep_normalization


def _validate_persisted_batches(root: Path, state: dict[str, Any]) -> dict[str, Any]:
    """Reconcile every committed ledger leg with the original Fastchess files."""
    leg_records: dict[tuple[int, str], dict[str, Any]] = {}
    canonical_ids: set[int] = set()
    finished_total = 0
    aborted_total = 0
    batch_reports: list[dict[str, Any]] = []

    for batch_dir in sorted((root / "batches").iterdir()):
        if not batch_dir.is_dir():
            continue
        validation_path = batch_dir / "validation.json"
        manifest_path = batch_dir / "manifest.json"
        if not validation_path.is_file() or not manifest_path.is_file():
            raise resume.ResumeError(f"Batch lacks validation or manifest: {batch_dir.name}")
        resume.verify_batch_manifest(batch_dir)
        validation = _json(validation_path)
        if validation.get("finished_games") != len(validation.get("legs", [])):
            raise resume.ResumeError(f"Finished-game count differs from parsed legs: {batch_dir.name}")
        if validation.get("finished_games", 0) < 1:
            raise resume.ResumeError(f"Committed batch has no finished game: {batch_dir.name}")
        finished_total += validation["finished_games"]
        aborted_total += validation.get("aborted_games", 0)

        pgn = batch_dir / "games.pgn"
        events = batch_dir / "events.ndjson"
        if not pgn.is_file() or not events.is_file():
            raise resume.ResumeError(f"Batch evidence files missing: {batch_dir.name}")
        pgn_games, pgn_errors = bench._parse_uci_pgn_file(pgn)
        if pgn_errors:
            raise resume.ResumeError(f"PGN errors in {batch_dir.name}: {pgn_errors}")
        event_lines = resume._read_event_lines(events)
        finished_ids = {
            e["game"] for e in event_lines if e.get("event") == "game_finished"
        }
        started_ids = {
            e["game"] for e in event_lines if e.get("event") == "game_started"
        }
        if finished_ids != set(pgn_games):
            raise resume.ResumeError(f"PGN/NDJSON GameId mismatch: {batch_dir.name}")
        if not finished_ids.issubset(started_ids):
            raise resume.ResumeError(f"Finished game without start: {batch_dir.name}")
        if len(finished_ids) != validation["finished_games"]:
            raise resume.ResumeError(f"Fastchess event count mismatch: {batch_dir.name}")

        for leg in validation.get("legs", []):
            pair_id = leg["pair_id"]
            color = leg["candidate_color"]
            key = (pair_id, color)
            if key in leg_records:
                raise resume.ResumeError(f"Duplicate real Fastchess leg in persisted batches: {key}")
            canonical_id = leg["canonical_game_id"]
            if canonical_id in canonical_ids:
                raise resume.ResumeError(f"Duplicate canonical game ID: {canonical_id}")
            canonical_ids.add(canonical_id)
            leg_records[key] = leg

        batch_reports.append({
            "batch_id": batch_dir.name,
            "started_games": validation["started_games"],
            "finished_games": validation["finished_games"],
            "aborted_games": validation.get("aborted_games", 0),
            "pair_ids": sorted({leg["pair_id"] for leg in validation.get("legs", [])}),
            "pgn_sha256": file_sha256(pgn),
            "events_sha256": file_sha256(events),
            "manifest_sha256": resume.hash_manifest(_json(manifest_path)),
        })

    if finished_total != 2 * state["completed_pairs"]:
        raise resume.ResumeError(
            f"Persisted Fastchess finished games={finished_total}; durable ledger expects "
            f"{2 * state['completed_pairs']}"
        )
    for key, pair in state["pairs"].items():
        pair_id = int(key)
        slots = pair.get("games", {})
        if pair.get("status") != "complete" or set(slots) != {"candidate_white", "candidate_black"}:
            raise resume.ResumeError(f"Pair {pair_id} is not a complete two-color pair")
        if slots["candidate_white"]["game_id"] == slots["candidate_black"]["game_id"]:
            raise resume.ResumeError(f"Pair {pair_id} reuses a canonical game ID")
        for color in ("candidate_white", "candidate_black"):
            record = slots[color]
            leg = leg_records.get((pair_id, color))
            if leg is None:
                raise resume.ResumeError(f"Ledger leg has no raw Fastchess source: pair={pair_id} color={color}")
            if (
                leg["candidate_result"] != record["result"]
                or leg["canonical_game_id"] != record["game_id"]
                or leg["opening_sha256"] != pair["opening_sha256"]
            ):
                raise resume.ResumeError(f"Ledger/raw PGN+NDJSON mismatch: pair={pair_id} color={color}")
            source_batch = root / "batches" / record["batch_id"]
            _same_file(source_batch / "games.pgn", record["evidence"]["pgn_sha256"], "PGN")
            _same_file(source_batch / "events.ndjson", record["evidence"]["events_sha256"], "NDJSON")

    expected_slots = {
        (int(pair_id), color)
        for pair_id, pair in state["pairs"].items()
        for color in pair.get("games", {})
    }
    if set(leg_records) != expected_slots:
        raise resume.ResumeError("Raw Fastchess legs and durable pair ledger are not bijective")
    attempts = sum(
        len(pair.get("attempts", [])) for pair in state["pairs"].values()
    )
    if attempts < aborted_total:
        raise resume.ResumeError("Aborted Fastchess attempts are missing from the durable ledger")

    return {
        "finished_games_from_fastchess": finished_total,
        "aborted_games_from_fastchess": aborted_total,
        "ledger_games": 2 * state["completed_pairs"],
        "ledger_pairs": state["completed_pairs"],
        "unique_canonical_game_ids": len(canonical_ids),
        "unique_pair_color_legs": len(leg_records),
        "batch_reports": batch_reports,
        "raw_leg_records": leg_records,
    }


def _continuous_summary_from_raw_legs(raw_legs: dict[tuple[int, str], dict[str, Any]]) -> dict[str, Any]:
    """Reduce the exact same real Fastchess result stream without batch boundaries."""
    pairs = sorted({pair_id for pair_id, _ in raw_legs})
    counts = {name: 0 for name in BINS}
    wdl = {"wins": 0, "draws": 0, "losses": 0}
    color_wdl = {
        "white": {"wins": 0, "draws": 0, "losses": 0},
        "black": {"wins": 0, "draws": 0, "losses": 0},
    }
    mapping = {
        ("W", "W"): "WW",
        ("W", "D"): "WD", ("D", "W"): "WD",
        ("W", "L"): "WL_DD", ("L", "W"): "WL_DD", ("D", "D"): "WL_DD",
        ("L", "D"): "LD", ("D", "L"): "LD",
        ("L", "L"): "LL",
    }
    for pair_id in pairs:
        white = raw_legs[(pair_id, "candidate_white")]["candidate_result"]
        black = raw_legs[(pair_id, "candidate_black")]["candidate_result"]
        counts[mapping[(white, black)]] += 1
        for color, result in (("white", white), ("black", black)):
            wdl[{"W": "wins", "D": "draws", "L": "losses"}[result]] += 1
            color_wdl[color][{"W": "wins", "D": "draws", "L": "losses"}[result]] += 1
    sprt = pentanomial_llr(counts)
    return {
        "completed_pairs": len(pairs),
        "games": 2 * len(pairs),
        "candidate_game_wdl": wdl,
        "candidate_color_wdl": color_wdl,
        "pentanomial_counts": counts,
        "log_likelihood": sprt["log_likelihood"],
        "log_likelihood_hex": sprt["log_likelihood_hex"],
        "lower_bound": sprt["lower_bound"],
        "upper_bound": sprt["upper_bound"],
        "decision": sprt["decision"],
        "finish_reason": "sprt_" + sprt["decision"] if sprt["decision"] != "inconclusive" else (
            "completed" if len(pairs) == 640 else "paused"
        ),
    }


def run_batch(
    *, fastchess: Path, root: Path, run_id: str, batch_pairs: int = 1,
    expected_start_pair: int,
) -> dict[str, Any]:
    root = root.resolve()
    fastchess = fastchess.resolve()
    resume.verify_artifact_manifest(root)
    state_path = root / "state.json"
    chain_path = root / "events.chain.ndjson"
    state_raw = _json(state_path)
    identity = state_raw.get("identity")
    if not isinstance(identity, dict):
        raise resume.ResumeError("Seed Artifact has no pinned experiment identity")
    if identity.get("mode") != "fixed_nodes":
        raise resume.ResumeError("This multi-run acceptance path is pinned to Fixed Nodes only")
    if identity.get("baseline_sha") != BASELINE_SHA or identity.get("candidate_sha") != CANDIDATE_SHA:
        raise resume.ResumeError("Pinned engine SHAs differ from the accepted SEARCH-61 pair")
    if identity.get("protocol") != PROTOCOL:
        raise resume.ResumeError("SEARCH-61 protocol constants changed")

    _git("diff", "--exit-code", identity["harness_sha"], "HEAD", "--", *PROTECTED_HARNESS_PATHS)
    opening_path = root / "openings.epd"
    opening_lines = [line.strip() for line in opening_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if len(opening_lines) != identity["opening_count"]:
        raise resume.ResumeError("Restored opening file count differs from pinned identity")
    rebuilt_identity = build_experiment_identity(
        harness_sha=identity["harness_sha"],
        shared_uci_bytes=(ROOT / "pychess_engine" / "uci.py").read_bytes(),
        fastchess_version=resume._version(fastchess),
        fastchess_binary=fastchess,
        opening_epd_lines=opening_lines,
        mode="fixed_nodes",
    )
    if rebuilt_identity != identity:
        raise resume.ResumeError("Restored Artifact identity does not match the pinned current environment")
    state = load_state(state_path, rebuilt_identity)
    verify_event_chain(chain_path, state)

    before = aggregate_pairs(state)
    before_pairs = copy.deepcopy(state["pairs"])
    plan = resume.plan_next_batch(state, batch_pairs=batch_pairs)
    if plan is None:
        raise resume.ResumeError("The durable ledger says no further batch is permitted")
    if plan["new_pairs"] != batch_pairs:
        raise resume.ResumeError(f"Unexpected planned pair count: {plan}")
    if plan["start_pair"] != expected_start_pair:
        raise resume.ResumeError(
            f"Durable state is not the expected predecessor: next pair={plan['start_pair']}, "
            f"expected={expected_start_pair}"
        )

    worktree_root = Path(tempfile.mkdtemp(prefix="search61-multibatch-worktrees-"))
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
            raise resume.ResumeError("Multi-batch run would change the Shared UCI Overlay")
        _install_epd_normalized_fastchess_parser(opening_lines)
        result = resume.run_next_fastchess_batch(
            binary=fastchess, state=state, state_path=state_path, chain=chain_path,
            root=root, openings_file=opening_path, baseline_dir=baseline_dir,
            candidate_dir=candidate_dir, run_id=str(run_id), batch_pairs=batch_pairs,
        )
        if result is None or result["plan"] != plan:
            raise resume.ResumeError("Operational batch runner did not execute the planned durable range")
        if result["process"]["returncode"] != 0 or result["interrupted"]:
            raise resume.ResumeError("A complete batch unexpectedly ended abnormally")
        if state["pairs"] == before_pairs:
            raise resume.ResumeError("Fastchess batch did not advance the durable pair ledger")
        for key, old_pair in before_pairs.items():
            if state["pairs"].get(key) != old_pair:
                raise resume.ResumeError(f"Previously completed pair {key} changed or was replayed")

        after = aggregate_pairs(state)
        if after["completed_pairs"] != before["completed_pairs"] + batch_pairs:
            raise resume.ResumeError("Completed-pair count did not advance by the planned batch size")
        validation_path = root / "batches" / result["batch_id"] / "validation.json"
        validation = _json(validation_path)
        expected_pair_ids = list(range(plan["start_pair"], plan["end_pair"] + 1))
        observed_pair_ids = sorted({item["pair_id"] for item in validation["legs"]})
        if (
            validation["started_games"] != plan["expected_new_games"]
            or validation["finished_games"] != plan["expected_new_games"]
            or validation.get("aborted_games", 0) != 0
            or validation.get("attempts")
            or observed_pair_ids != expected_pair_ids
        ):
            raise resume.ResumeError("Real Fastchess batch did not complete exactly the planned new games")
        for pair_id in expected_pair_ids:
            colors = {
                item["candidate_color"] for item in validation["legs"]
                if item["pair_id"] == pair_id
            }
            if colors != {"candidate_white", "candidate_black"}:
                raise resume.ResumeError(f"Pair {pair_id} lacks exactly one game per Candidate color")

        verify_event_chain(chain_path, state)
        reconciled = _validate_persisted_batches(root, state)
        continuous = _continuous_summary_from_raw_legs(reconciled.pop("raw_leg_records"))
        comparison_fields = (
            "completed_pairs", "games", "candidate_game_wdl", "candidate_color_wdl",
            "pentanomial_counts", "log_likelihood_hex", "lower_bound", "upper_bound", "decision",
        )
        mismatches = {
            field: {"continuous_raw_results": continuous[field], "segmented_ledger": after[field]}
            for field in comparison_fields if continuous[field] != after[field]
        }
        if mismatches:
            raise resume.ResumeError(f"Continuous/segmented cumulative statistics differ: {mismatches}")

        config_output = _json(root / "batches" / result["batch_id"] / "config.output.json")
        stat_key = "PyChess-candidate vs PyChess-baseline"
        expected_fastchess_stats = make_fastchess_stats_config(config_output, state)["stats"][stat_key]
        actual_fastchess_stats = config_output.get("stats", {}).get(stat_key)
        if resume._stats_projection(actual_fastchess_stats) != resume._stats_projection(expected_fastchess_stats):
            raise resume.ResumeError("Fastchess config.output.json cumulative stats differ from the durable ledger")

        report = {
            "run_id": str(run_id),
            "tested_head": _git("rev-parse", "HEAD"),
            "parent_pair_count": before["completed_pairs"],
            "completed_pair_count": after["completed_pairs"],
            "plan": plan,
            "batch_id": result["batch_id"],
            "batch_manifest_sha256": resume.hash_manifest(result["manifest"]),
            "state_sha256": state["state_sha256"],
            "event_chain_tip": state["event_chain_tip"],
            "raw_evidence_reconciliation": reconciled,
            "continuous_vs_segmented": {
                "equal": True,
                "compared_fields": list(comparison_fields),
                "continuous_raw_results": continuous,
                "segmented_ledger": after,
                "all_five_pentanomial_bins_observed": all(
                    after["pentanomial_counts"][key] > 0 for key in BINS
                ),
                "unobserved_bins": [
                    key for key in BINS if after["pentanomial_counts"][key] == 0
                ],
                "llr_hex": after["log_likelihood_hex"],
                "lower_bound": after["lower_bound"],
                "upper_bound": after["upper_bound"],
                "sprt_decision": after["decision"],
            },
            "fastchess_config_output_stats": actual_fastchess_stats,
            "reconstructed_stats": expected_fastchess_stats,
            "fastchess_stats_equal": True,
            "full_strength_tournament_started": False,
        }
        resume._json_write(root / "multi-batch-run-report.json", report)
        resume.write_artifact_manifest(root)
        resume.verify_artifact_manifest(root)
        return report
    finally:
        bench.remove_engine_worktrees(worktrees)
        import shutil
        shutil.rmtree(worktree_root, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fastchess", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--batch-pairs", type=int, default=1)
    parser.add_argument("--expected-start-pair", type=int, required=True)
    args = parser.parse_args()
    try:
        report = run_batch(
            fastchess=args.fastchess, root=args.root, run_id=args.run_id,
            batch_pairs=args.batch_pairs, expected_start_pair=args.expected_start_pair,
        )
        print(json.dumps(report, sort_keys=True, indent=2))
        return 0
    except (OSError, subprocess.CalledProcessError, resume.ResumeError, ValueError) as exc:
        try:
            if args.root.exists():
                resume._json_write(args.root / "multi-batch-failure.json", {
                    "run_id": args.run_id, "error_type": type(exc).__name__, "error": str(exc),
                    "tested_head": _git("rev-parse", "HEAD"),
                })
        except Exception:
            pass
        print(f"SEARCH-61 multi-batch run failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
