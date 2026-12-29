#!/usr/bin/env python3
"""Paired benchmark of default MVV-LVA and opt-in experimental SEE ordering."""
from __future__ import annotations

import json
import os
import statistics
import sys
import time
from pathlib import Path

POLICY_ROOT = Path(__file__).resolve().parents[1]
TARGET_ROOT = Path(os.environ.get("PYCHESS_TARGET_ROOT") or POLICY_ROOT).resolve()
try:
    from .benchmark_runtime_guard import require_authorized_measurement
except ImportError:
    from benchmark_runtime_guard import require_authorized_measurement

# Import the guard from this trusted script directory before exposing target code.
sys.path.insert(0, str(TARGET_ROOT))



DEPTH = 5
REPEATS = 5
GAMES = {
    "start_position": (),
    "italian_middlegame": (
        "e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "g8f6",
        "d2d3", "f8c5", "e1g1", "d7d6", "c2c3", "e8g8", "b1d2",
    ),
    "scandinavian_middlegame": (
        "e2e4", "d7d5", "e4d5", "d8d5", "b1c3", "d5a5",
        "d2d4", "g8f6", "g1f3", "c7c6", "f1c4", "e7e6", "e1g1",
    ),
}


def build_position(moves):
    pos = Position()
    for token in moves:
        move = uci_to_move(pos, token)
        if move is None:
            raise RuntimeError(f"Invalid benchmark move {token} in {pos.to_fen()}")
        pos.make_move(move)
    return pos


def run_one(position_moves, use_see_ordering):
    pos = build_position(position_moves)
    config = SearchConfig(use_see_ordering=use_see_ordering)
    searcher = Searcher(pos, TranspositionTable(16), movetime=60.0, config=config)
    started = time.perf_counter()
    best, pv = searcher.search_with_pv(DEPTH, silent=True)
    elapsed = max(time.perf_counter() - started, 1e-9)
    return {
        "nodes": searcher.nodes,
        "elapsed_seconds": round(elapsed, 6),
        "nps": round(searcher.nodes / elapsed),
        "bestmove": move_to_uci(best) if best is not None else None,
        "pv": [move_to_uci(move) for move in pv[:6]],
        "score": searcher.prev_score,
    }


def main():
    require_authorized_measurement("see")
    global eval_mod, Position, move_to_uci, uci_to_move, SearchConfig, Searcher, TranspositionTable
    from pychess_engine import eval as eval_mod
    from pychess_engine.position import Position, move_to_uci, uci_to_move
    from pychess_engine.search import SearchConfig, Searcher
    from pychess_engine.tt import TranspositionTable
    methods = {
        "legacy_mvv_lva": False,
        "experimental_selective_see": True,
    }
    results = {}
    for name, history in GAMES.items():
        samples = {method: [] for method in methods}
        for repeat in range(REPEATS):
            order = list(methods.items())
            if repeat % 2:
                order.reverse()
            for method_name, use_see in order:
                samples[method_name].append(run_one(history, use_see))
        summary = {}
        for method_name, rows in samples.items():
            summary[method_name] = {
                "median_nodes": statistics.median(row["nodes"] for row in rows),
                "median_nps": round(statistics.median(row["nps"] for row in rows)),
                "median_elapsed_seconds": round(
                    statistics.median(row["elapsed_seconds"] for row in rows), 6
                ),
                "bestmoves": [row["bestmove"] for row in rows],
                "scores": [row["score"] for row in rows],
                "samples": rows,
            }
        results[name] = summary

    print("SEE_ORDERING_BENCHMARK=" + json.dumps({
        "target_sha": os.environ.get("PYCHESS_TARGET_SHA") or os.environ.get("GITHUB_SHA"),
        "target_tree_sha": os.environ.get("PYCHESS_TARGET_TREE_SHA"),
        "workflow_source_sha": os.environ.get("PYCHESS_TRUSTED_WORKFLOW_SHA"),
        "workflow_run_id": os.environ.get("GITHUB_RUN_ID"),
        "workflow_run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
        "event_sha": os.environ.get("GITHUB_SHA"),
        "depth": DEPTH,
        "repeats": REPEATS,
        "positions": {name: list(history) for name, history in GAMES.items()},
        "results": results,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
