#!/usr/bin/env python3
"""Paired A/B benchmark for selective legal-move generation in quiescence.

Legacy materializes every legal move at each quiescence node, then filters
captures/promotions. Optimized generates only legal captures/promotions unless
the side is in check; if no such move exists it performs a short legal-move
existence check to preserve stalemate detection.

The benchmark requires identical completed depth, best move, score, PV and
node count for every paired trial. Wall-clock medians are descriptive
microbenchmark evidence, not Elo or playing-strength evidence.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import io
import json
import os
import platform
from pathlib import Path
import statistics
import subprocess
import sys
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pychess_engine import search as search_module
from pychess_engine.position import Position, move_to_uci
from pychess_engine.search import SearchConfig, Searcher
from pychess_engine.tt import TranspositionTable


POSITIONS = (
    (
        "opening-start",
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
    ),
    (
        "kiwipete-middlegame",
        "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
    ),
    (
        "rook-pawn-endgame",
        "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
    ),
)

SEARCH_CONFIG = {
    "use_tt": True,
    "use_quiesce": True,
    "use_null_move": True,
    "use_lmr": True,
    "use_pvs": True,
    "use_aspiration": True,
    "use_killers_history": True,
    "use_see_ordering": False,
}


class TrackingSearcher(Searcher):
    """Track only fully completed root iterations."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.completed_depth = 0

    def _print_info(self, depth, pvs):
        super()._print_info(depth, pvs)
        self.completed_depth = max(self.completed_depth, depth)


def legacy_quiescence_legal_moves(position, in_check):
    """Exact previous terminal check: build the complete legal move list."""
    moves = position.legal_moves()
    return moves, not moves


def git_commit() -> str | None:
    if os.environ.get("GITHUB_SHA"):
        return os.environ["GITHUB_SHA"]
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def run_trial(
    fen: str,
    mode: str,
    depth: int,
    timeout_seconds: float,
    hash_mb: int,
) -> dict:
    position = Position(fen, strict_fen=True)
    before = copy.deepcopy(position.__dict__)
    output = io.StringIO()
    searcher = TrackingSearcher(
        position,
        TranspositionTable(hash_mb),
        movetime=timeout_seconds,
        config=SearchConfig(),
        output_stream=output,
    )
    started = time.perf_counter()
    if mode == "legacy":
        with patch.object(
            search_module,
            "_quiescence_legal_moves",
            new=legacy_quiescence_legal_moves,
        ):
            best, pv = searcher.search_with_pv(max_depth=depth, silent=False)
    elif mode == "optimized":
        best, pv = searcher.search_with_pv(max_depth=depth, silent=False)
    else:
        raise ValueError(f"Unknown benchmark mode: {mode}")
    elapsed = max(time.perf_counter() - started, 1e-9)

    return {
        "mode": mode,
        "fen": fen,
        "requested_depth": depth,
        "completed_depth": searcher.completed_depth,
        "completed_requested_depth": searcher.completed_depth == depth,
        "bestmove": move_to_uci(best) if best is not None else None,
        "score": searcher.prev_score if searcher.completed_depth else None,
        "pv": [move_to_uci(move) for move in pv],
        "nodes": searcher.nodes,
        "elapsed_seconds": round(elapsed, 6),
        "nps": round(searcher.nodes / elapsed),
        "hash_mb": hash_mb,
        "timeout_seconds": timeout_seconds,
        "position_restored": position.__dict__ == before,
    }


def validate_pair(legacy: dict, optimized: dict) -> list[str]:
    errors = []
    for key in ("completed_depth", "bestmove", "score", "pv", "nodes"):
        if legacy.get(key) != optimized.get(key):
            errors.append(
                f"{key} mismatch: legacy={legacy.get(key)!r}, "
                f"optimized={optimized.get(key)!r}"
            )
    for mode, row in (("legacy", legacy), ("optimized", optimized)):
        if not row["completed_requested_depth"]:
            errors.append(
                f"{mode} did not complete requested depth "
                f"{row['requested_depth']} (completed {row['completed_depth']})"
            )
        if not row["bestmove"] or not row["pv"]:
            errors.append(f"{mode} returned no usable bestmove/PV")
        if not row["position_restored"]:
            errors.append(f"{mode} failed to restore the root position")
    return errors


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--depth", type=int, default=5)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--timeout-seconds", type=float, default=90.0)
    parser.add_argument("--hash-mb", type=int, default=32)
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "artifacts/quiescence-generation-ab.json",
    )
    args = parser.parse_args(argv)
    if not 1 <= args.depth <= 8:
        parser.error("--depth must be between 1 and 8")
    if not 1 <= args.repetitions <= 10:
        parser.error("--repetitions must be between 1 and 10")
    if not 1 <= args.timeout_seconds <= 600:
        parser.error("--timeout-seconds must be between 1 and 600")
    if not 1 <= args.hash_mb <= 4096:
        parser.error("--hash-mb must be between 1 and 4096")
    return args


def summarize(rows: list[dict]) -> list[dict]:
    summary = []
    for name, _fen in POSITIONS:
        groups = {
            mode: [
                row for row in rows
                if row["position"] == name and row["mode"] == mode
            ]
            for mode in ("legacy", "optimized")
        }
        for mode, trials in groups.items():
            if not trials:
                raise RuntimeError(f"Missing {mode} trials for {name}")
        legacy_seconds = statistics.median(
            row["elapsed_seconds"] for row in groups["legacy"]
        )
        optimized_seconds = statistics.median(
            row["elapsed_seconds"] for row in groups["optimized"]
        )
        legacy_nps = statistics.median(row["nps"] for row in groups["legacy"])
        optimized_nps = statistics.median(row["nps"] for row in groups["optimized"])
        summary.append({
            "position": name,
            "depth": rows[0]["requested_depth"],
            "repetitions": len(groups["legacy"]),
            "legacy_median_seconds": round(legacy_seconds, 6),
            "optimized_median_seconds": round(optimized_seconds, 6),
            "elapsed_time_reduction_percent": round(
                (1 - optimized_seconds / legacy_seconds) * 100, 2
            ) if legacy_seconds else None,
            "legacy_median_nps": round(legacy_nps),
            "optimized_median_nps": round(optimized_nps),
            "scores_and_search_outputs_identical": all(
                not validate_pair(legacy, optimized)
                for legacy, optimized in zip(
                    groups["legacy"], groups["optimized"]
                )
            ),
        })
    return summary


def main() -> int:
    args = parse_args()
    rows = []
    pair_errors = []
    started_at = dt.datetime.now(dt.timezone.utc).isoformat()
    for name, fen in POSITIONS:
        for repetition in range(args.repetitions):
            order = ("legacy", "optimized")
            if repetition % 2:
                order = tuple(reversed(order))
            pair = {}
            for mode in order:
                result = run_trial(
                    fen,
                    mode,
                    args.depth,
                    args.timeout_seconds,
                    args.hash_mb,
                )
                result["position"] = name
                result["repetition"] = repetition + 1
                rows.append(result)
                pair[mode] = result
            pair_errors.extend(
                {
                    "position": name,
                    "repetition": repetition + 1,
                    "error": error,
                }
                for error in validate_pair(pair["legacy"], pair["optimized"])
            )

    report = {
        "kind": "pychess-quiescence-generation-ab",
        "schema_version": 1,
        "event_sha": os.environ.get("GITHUB_SHA"),
        "checked_out_sha": git_commit(),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "started_at_utc": started_at,
        "depth": args.depth,
        "repetitions": args.repetitions,
        "hash_mb": args.hash_mb,
        "timeout_seconds": args.timeout_seconds,
        "search_config": SEARCH_CONFIG,
        "paired_search_outputs_identical": not pair_errors,
        "pair_errors": pair_errors,
        "summary": summarize(rows),
        "results": rows,
        "interpretation": (
            "Microbenchmark only. Exact search-output equality is required. "
            "Elapsed-time changes are not Elo or playing-strength evidence."
        ),
        "status": "PASS" if not pair_errors else "FAIL",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        "QUIESCENCE_GENERATION_AB="
        + json.dumps(report, ensure_ascii=False, sort_keys=True)
    )
    return 0 if not pair_errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
