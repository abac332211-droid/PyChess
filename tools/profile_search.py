#!/usr/bin/env python3
"""Collect deterministic cProfile hotspots for the current chess search.

This is a profiling instrument, not a strength benchmark. Its node cap makes
work comparable across runs; cProfile timings are diagnostic and must not be
used as standalone performance claims.
"""
from __future__ import annotations

import argparse
import cProfile
import io
import json
import os
from pathlib import Path
import platform
import pstats
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pychess_engine.position import Position, move_to_uci
from pychess_engine.search import Searcher
from pychess_engine.tt import TranspositionTable


PROFILE_POSITIONS = (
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


def parse_completed_depth(info_output: str) -> int:
    """Return the greatest depth actually published as a completed info line."""
    depths = []
    for line in info_output.splitlines():
        tokens = line.split()
        if len(tokens) >= 3 and tokens[:2] == ["info", "depth"]:
            try:
                depth = int(tokens[2])
            except ValueError:
                continue
            if depth > 0:
                depths.append(depth)
    return max(depths, default=0)


def profile_rows_from_stats(stats: dict, limit: int = 30) -> list[dict]:
    """Convert pstats entries to stable, repository-relative JSON rows."""
    if limit < 1:
        raise ValueError("limit must be positive")
    rows = []
    root = ROOT.resolve()
    for (filename, line_number, function), values in stats.items():
        primitive_calls, total_calls, self_seconds, cumulative_seconds, _callers = values
        try:
            relative = Path(filename).resolve().relative_to(root).as_posix()
        except (OSError, ValueError):
            continue
        rows.append({
            "file": relative,
            "line": int(line_number),
            "function": str(function),
            "primitive_calls": int(primitive_calls),
            "calls": int(total_calls),
            "self_seconds": round(float(self_seconds), 6),
            "cumulative_seconds": round(float(cumulative_seconds), 6),
        })
    rows.sort(
        key=lambda row: (
            -row["cumulative_seconds"],
            -row["self_seconds"],
            row["file"],
            row["line"],
            row["function"],
        )
    )
    return rows[:limit]


def profile_position(name: str, fen: str, node_limit: int, hash_mb: int) -> dict:
    position = Position(fen)
    if not position.legal_moves():
        raise RuntimeError(f"Profile corpus position has no legal moves: {name}")

    output = io.StringIO()
    searcher = Searcher(
        position,
        TranspositionTable(hash_mb),
        movetime=600.0,
        node_limit=node_limit,
        output_stream=output,
    )
    profiler = cProfile.Profile()
    started = time.perf_counter()
    profiler.enable()
    try:
        best, pv = searcher.search_with_pv(max_depth=8, silent=False)
    finally:
        profiler.disable()
    elapsed = max(time.perf_counter() - started, 1e-9)
    completed_depth = parse_completed_depth(output.getvalue())

    return {
        "position": name,
        "fen": fen,
        "node_limit": node_limit,
        "nodes": searcher.nodes,
        "node_limit_reached": searcher.nodes >= node_limit,
        "completed_depth": completed_depth,
        "bestmove": move_to_uci(best) if best is not None else None,
        "pv": [move_to_uci(move) for move in pv],
        "score": searcher.prev_score if completed_depth else None,
        "profiled_wall_seconds": round(elapsed, 6),
        "profiled_nps_estimate": round(searcher.nodes / elapsed),
        "top_cumulative_functions": profile_rows_from_stats(
            pstats.Stats(profiler).stats
        ),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--node-limit",
        type=int,
        default=100_000,
        help="Per-position node cap (default: 100000).",
    )
    parser.add_argument("--hash-mb", type=int, default=32)
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "artifacts/search-profile-baseline.json",
    )
    return parser


def parse_args(argv: list[str] | None = None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not 1 <= args.node_limit <= 5_000_000:
        parser.error("--node-limit must be between 1 and 5000000")
    if not 1 <= args.hash_mb <= 4096:
        parser.error("--hash-mb must be between 1 and 4096")
    return args


def main() -> int:
    args = parse_args()
    report = {
        "kind": "pychess-search-cprofile-baseline",
        "schema_version": 1,
        "event_sha": os.environ.get("GITHUB_SHA"),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "node_limit_per_position": args.node_limit,
        "hash_mb": args.hash_mb,
        "profile_warning": (
            "cProfile adds overhead; use these rows to locate hotspots, "
            "not to claim an engine speedup."
        ),
        "positions": [
            profile_position(name, fen, args.node_limit, args.hash_mb)
            for name, fen in PROFILE_POSITIONS
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print("SEARCH_PROFILE_BASELINE=" + json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
