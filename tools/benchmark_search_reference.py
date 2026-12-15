#!/usr/bin/env python3
"""Run PyChess against a small, fixed EPD regression suite through the real UCI bridge.

The suite is a project-owned regression seed, not an independent rating test.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import sys

import chess

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from educational_arrows.server import EngineBridge
from pychess_engine.position import Position, uci_to_move


DEFAULT_SUITE = ROOT / "tests" / "data" / "search_reference.epd"


def load_epd_suite(path: Path = DEFAULT_SUITE) -> tuple[list[dict], str]:
    """Parse standard EPD operations and validate each position and target move."""
    raw_bytes = path.read_bytes()
    digest = hashlib.sha256(raw_bytes).hexdigest()
    records = []
    for line_number, raw_line in enumerate(raw_bytes.decode("utf-8").splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            board, operations = chess.Board.from_epd(line)
        except (ValueError, IndexError) as exc:
            raise ValueError(f"Invalid EPD on line {line_number}: {exc}") from exc
        # A claimable 50-move draw is still a playable root position: the
        # engine may have a winning move that avoids accepting the claim.
        if not board.is_valid() or board.is_game_over(claim_draw=False):
            raise ValueError(f"EPD line {line_number} is invalid or automatically terminal")
        best_moves = [move.uci() for move in operations.get("bm", [])]
        avoid_moves = [move.uci() for move in operations.get("am", [])]
        if bool(best_moves) == bool(avoid_moves):
            raise ValueError(
                f"EPD line {line_number} must declare exactly one of bm or am"
            )
        fen = board.fen(en_passant="fen")
        position = Position(fen, strict_fen=True)
        if not position.legal_moves():
            raise ValueError(f"EPD line {line_number} has no legal moves")
        for target in best_moves + avoid_moves:
            if uci_to_move(position, target) is None:
                raise ValueError(
                    f"EPD line {line_number} contains illegal reference move {target}"
                )
        record_id = operations.get("id")
        if not isinstance(record_id, str) or not record_id:
            raise ValueError(f"EPD line {line_number} is missing a non-empty id")
        theme = operations.get("theme", "unspecified")
        records.append({
            "id": record_id,
            "theme": theme,
            "fen": fen,
            "bm": best_moves,
            "am": avoid_moves,
            "line": line_number,
        })
    if not records:
        raise ValueError(f"EPD suite {path} is empty")
    ids = [record["id"] for record in records]
    if len(ids) != len(set(ids)):
        raise ValueError("EPD record ids must be unique")
    return records, digest


def move_matches_reference(record: dict, bestmove: str | None) -> bool:
    """Check bm membership or ensure every am move is avoided."""
    if not bestmove:
        return False
    if record["bm"]:
        return bestmove in record["bm"]
    return bestmove not in record["am"]


def validate_pv(fen: str, pv: list[str]) -> tuple[bool, list[str]]:
    """Validate every UCI move in a PV by replaying it from the EPD root."""
    position = Position(fen, strict_fen=True)
    validated = []
    for token in pv:
        if position.automatic_draw_status() is not None:
            break
        move = uci_to_move(position, token)
        if move is None:
            return False, validated
        position.make_move(move)
        validated.append(token)
    return len(validated) == len(pv), validated


def summarize_depth_stability(depth_rows: list[dict]) -> dict:
    """Describe bestmove, PV-prefix, and centipawn changes across completed depths."""
    completed = [
        row for row in depth_rows
        if row.get("completed_depth") == row.get("depth_requested")
        and row.get("bestmove")
    ]
    bestmove_changes = 0
    pv_prefix_ratios = []
    cp_deltas = []
    adjacent_pairs = 0

    for previous, current in zip(completed, completed[1:]):
        if current["depth_requested"] != previous["depth_requested"] + 1:
            continue
        adjacent_pairs += 1
        if current["bestmove"] != previous["bestmove"]:
            bestmove_changes += 1

        previous_pv = previous.get("pv") or []
        current_pv = current.get("pv") or []
        if previous.get("pv_valid") and current.get("pv_valid") and previous_pv and current_pv:
            common = 0
            for left, right in zip(previous_pv, current_pv):
                if left != right:
                    break
                common += 1
            pv_prefix_ratios.append(
                common / min(len(previous_pv), len(current_pv))
            )

        previous_score = previous.get("score")
        current_score = current.get("score")
        if (
            isinstance(previous_score, dict)
            and isinstance(current_score, dict)
            and previous_score.get("kind") == "cp"
            and current_score.get("kind") == "cp"
            and type(previous_score.get("value")) is int
            and type(current_score.get("value")) is int
        ):
            cp_deltas.append(abs(current_score["value"] - previous_score["value"]))

    return {
        "completed_depths": [row["depth_requested"] for row in completed],
        "adjacent_completed_depth_pairs": adjacent_pairs,
        "bestmove_changes_between_adjacent_depths": bestmove_changes,
        "bestmove_stable_across_completed_depths": (
            bestmove_changes == 0 if adjacent_pairs else None
        ),
        "mean_pv_common_prefix_ratio": (
            round(sum(pv_prefix_ratios) / len(pv_prefix_ratios), 4)
            if pv_prefix_ratios else None
        ),
        "mean_absolute_cp_delta": (
            round(sum(cp_deltas) / len(cp_deltas), 2) if cp_deltas else None
        ),
        "cp_score_pairs": len(cp_deltas),
        "pv_comparison_pairs": len(pv_prefix_ratios),
    }


def run_suite(records: list[dict], depth: int, depth_ladder: bool = False) -> dict:
    bridge = EngineBridge()
    results = []
    try:
        for record in records:
            row = {
                "id": record["id"],
                "theme": record["theme"],
                "fen": record["fen"],
                "depth_requested": depth,
                "expected_best_moves": record["bm"],
                "moves_to_avoid": record["am"],
            }
            depth_results = []
            requested_depths = range(1, depth + 1) if depth_ladder else (depth,)
            for requested_depth in requested_depths:
                depth_row = {
                    "depth_requested": requested_depth,
                    "bestmove": None,
                    "completed_depth": None,
                    "score": None,
                    "pv": [],
                    "pv_valid": False,
                    "nodes": None,
                    "nps": None,
                    "elapsedMs": None,
                    "stopReason": None,
                    "passed": False,
                    "failure_reasons": [],
                }
                try:
                    search = bridge.best_move_analysis(
                        record["fen"], depth=requested_depth, multipv=1
                    )
                    info = search.get("info") or {}
                    bestmove = search.get("bestmove")
                    pv = info.get("pv") if isinstance(info.get("pv"), list) else []
                    pv_valid, validated_pv = validate_pv(record["fen"], pv)
                    reasons = []
                    if not bestmove:
                        reasons.append("missing_bestmove")
                    else:
                        position = Position(record["fen"], strict_fen=True)
                        if uci_to_move(position, bestmove) is None:
                            reasons.append("illegal_bestmove")
                    if not pv:
                        reasons.append("missing_pv")
                    if info.get("depth") != requested_depth:
                        reasons.append("requested_depth_not_completed")
                    if not pv_valid:
                        reasons.append("illegal_or_truncated_pv")
                    if pv and bestmove and pv[0] != bestmove:
                        reasons.append("pv_root_differs_from_bestmove")
                    if requested_depth == depth and not move_matches_reference(record, bestmove):
                        reasons.append("reference_move_mismatch")
                    depth_row.update({
                        "bestmove": bestmove,
                        "completed_depth": info.get("depth"),
                        "score": info.get("score"),
                        "pv": validated_pv,
                        "pv_valid": pv_valid,
                        "nodes": search.get("nodes"),
                        "nps": search.get("nps"),
                        "elapsedMs": search.get("elapsedMs"),
                        "stopReason": search.get("stopReason"),
                        "passed": not reasons,
                        "failure_reasons": reasons,
                    })
                except Exception as exc:  # retain a per-depth failure in the report
                    depth_row["failure_reasons"] = [
                        f"{type(exc).__name__}: {exc}"
                    ]
                    depth_results.append(depth_row)
                    break
                depth_results.append(depth_row)

            final_depth = depth_results[-1] if depth_results else {}
            row.update({
                key: final_depth.get(key)
                for key in (
                    "bestmove", "completed_depth", "score", "pv", "pv_valid",
                    "nodes", "nps", "elapsedMs", "stopReason", "passed",
                    "failure_reasons",
                )
            })
            if "passed" not in row or row["passed"] is None:
                row["passed"] = False
            if not row.get("failure_reasons"):
                row["failure_reasons"] = []
            row["depth_results"] = depth_results
            if depth_ladder:
                row["depth_stability"] = summarize_depth_stability(depth_results)
            results.append(row)
    finally:
        bridge.close()

    passed = sum(1 for item in results if item["passed"])
    stability_rows = [
        item["depth_stability"] for item in results if "depth_stability" in item
    ]
    stability_summary = None
    if depth_ladder:
        valid_stable = [
            item["bestmove_stable_across_completed_depths"]
            for item in stability_rows
            if item["bestmove_stable_across_completed_depths"] is not None
        ]
        stability_summary = {
            "positions_with_depth_comparisons": len(valid_stable),
            "positions_stable_across_completed_depths": sum(valid_stable),
            "total_adjacent_completed_depth_pairs": sum(
                item["adjacent_completed_depth_pairs"] for item in stability_rows
            ),
            "total_bestmove_changes": sum(
                item["bestmove_changes_between_adjacent_depths"]
                for item in stability_rows
            ),
            "interpretation": (
                "Descriptive diagnostic only; search moves, PVs, and scores may "
                "legitimately change as the horizon grows."
            ),
        }

    return {
        "schema_version": 1,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "tested_commit": os.environ.get("GITHUB_SHA"),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "machine": platform.machine(),
        },
        "suite": {
            "path": "tests/data/search_reference.epd",
            "sha256": SUITE_SHA256,
            "count": len(records),
            "depth": depth,
            "depth_ladder": depth_ladder,
            "scope": "project_regression_seed_not_strength_or_elo_rating",
        },
        "summary": {
            "status": "PASS" if passed == len(results) else "FAIL",
            "positions": len(results),
            "passed": passed,
            "failed": len(results) - passed,
            "depth_stability": stability_summary,
        },
        "results": results,
    }


SUITE_SHA256 = ""


def main() -> int:
    global SUITE_SHA256
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", type=Path, default=DEFAULT_SUITE)
    parser.add_argument("--depth", type=int, default=2)
    parser.add_argument(
        "--depth-ladder",
        action="store_true",
        help="Search every depth from 1 through --depth and report bestmove/PV/score stability",
    )
    parser.add_argument("--output", type=Path, default=Path("artifacts/search-reference.json"))
    args = parser.parse_args()
    if isinstance(args.depth, bool) or not 1 <= args.depth <= 8:
        parser.error("--depth must be between 1 and 8")
    try:
        records, SUITE_SHA256 = load_epd_suite(args.suite)
        report = run_suite(records, args.depth, depth_ladder=args.depth_ladder)
    except (OSError, ValueError) as exc:
        print(f"Search reference benchmark failed closed: {exc}", file=sys.stderr)
        return 2
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report["summary"], ensure_ascii=False, sort_keys=True), flush=True)
    print(f"Report: {args.output}", flush=True)
    return 0 if report["summary"]["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
