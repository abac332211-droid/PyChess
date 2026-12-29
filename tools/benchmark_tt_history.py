#!/usr/bin/env python3
"""Compare legacy multiset and ordered-history TT keys on one fixed search."""
from __future__ import annotations

import json
import os
from pathlib import Path
import statistics
import sys
import time

POLICY_ROOT = Path(__file__).resolve().parents[1]
TARGET_ROOT = Path(os.environ.get("PYCHESS_TARGET_ROOT") or POLICY_ROOT).resolve()
try:
    from .benchmark_runtime_guard import require_authorized_measurement
except ImportError:
    from benchmark_runtime_guard import require_authorized_measurement

# Import the guard from this trusted script directory before exposing target code.
sys.path.insert(0, str(TARGET_ROOT))


HISTORY = (
    "g1f3", "g8f6", "b1c3", "b8c6",
    "c3b1", "c6b8", "f3g1", "f6g8",
    "g1f3", "g8f6",
)
DEPTH = 6
REPEATS = 7



def position_with_reversible_history():
    """Build the same legal, reversible 10-ply game history for every sample."""
    pos = Position()
    for token in HISTORY:
        move = uci_to_move(pos, token)
        if move is None:
            raise RuntimeError(f"Benchmark history contains illegal move: {token}")
        pos.make_move(move)
    if pos.halfmove != len(HISTORY):
        raise RuntimeError(
            f"Benchmark position lost reversible plies: {pos.halfmove} != {len(HISTORY)}"
        )
    return pos


def ordered_recompute_key(pos, ply=0):
    """Recompute the rolling signature for this all-reversible benchmark game."""
    rule50 = min(max(pos.halfmove, 0), len(search_module.Z_RULE50) - 1)
    max_back = min(
        max(0, len(pos.history) - 1 - pos.rep_floor),
        max(0, pos.halfmove),
    )
    start = len(pos.history) - 1 - max_back
    segment = pos.history[start:]
    context = repetition_context_reset(segment[0])
    for board_hash in segment[1:]:
        context = repetition_context_step(context, board_hash)
    search_boundary = min(max(int(ply), 0), max_back)
    ply_key = (search_boundary * 0x9E3779B97F4A7C15) & ((1 << 64) - 1)
    return pos.hash ^ search_module.Z_RULE50[rule50] ^ context ^ ply_key


def main() -> None:
    require_authorized_measurement("tt")
    global search_module, Position, move_to_uci, uci_to_move
    global repetition_context_reset, repetition_context_step, Searcher, TranspositionTable
    from pychess_engine import search as search_module
    from pychess_engine.position import (
        Position, move_to_uci, uci_to_move,
        repetition_context_reset, repetition_context_step,
    )
    from pychess_engine.search import Searcher
    from pychess_engine.tt import TranspositionTable
    ordered_key = search_module.transposition_key
    methods = {
        "ordered_full_recompute": ordered_recompute_key,
        "ordered_incremental": ordered_key,
    }
    samples = {name: [] for name in methods}
    try:
        for iteration in range(REPEATS):
            order = list(methods.items())
            if iteration % 2:
                order.reverse()
            for name, key_function in order:
                search_module.transposition_key = key_function
                position = position_with_reversible_history()
                if ordered_recompute_key(position) != ordered_key(position):
                    raise AssertionError("Incremental TT key differs from full-history recomputation")
                searcher = Searcher(
                    position, TranspositionTable(16), movetime=60.0
                )
                started = time.perf_counter()
                best, _pv = searcher.search_with_pv(DEPTH, silent=True)
                elapsed = max(time.perf_counter() - started, 1e-9)
                samples[name].append({
                    "nodes": searcher.nodes,
                    "elapsed_seconds": round(elapsed, 6),
                    "nps": round(searcher.nodes / elapsed),
                    "bestmove": move_to_uci(best) if best is not None else None,
                })
    finally:
        search_module.transposition_key = ordered_key

    summary = {}
    for name, rows in samples.items():
        summary[name] = {
            "median_nodes": statistics.median(row["nodes"] for row in rows),
            "median_nps": round(statistics.median(row["nps"] for row in rows)),
            "samples": rows,
        }
    print("TT_HISTORY_BENCHMARK=" + json.dumps({
        "target_sha": os.environ.get("PYCHESS_TARGET_SHA"),
        "target_tree_sha": os.environ.get("PYCHESS_TARGET_TREE_SHA"),
        "workflow_source_sha": os.environ.get("PYCHESS_TRUSTED_WORKFLOW_SHA"),
        "workflow_run_id": os.environ.get("GITHUB_RUN_ID"),
        "workflow_run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
        "event_sha": os.environ.get("PYCHESS_EVENT_SHA") or os.environ.get("GITHUB_SHA"),
        "checked_out_sha": os.environ.get("PYCHESS_CHECKED_OUT_SHA"),
        "pr_head_sha": os.environ.get("PYCHESS_PR_HEAD_SHA"),
        "pr_base_sha": os.environ.get("PYCHESS_PR_BASE_SHA"),
        "pr_event_merge_sha": os.environ.get("PYCHESS_PR_EVENT_MERGE_SHA"),
        "pr_merge_sha": os.environ.get("PYCHESS_PR_MERGE_SHA"),
        "pr_merge_parent_base_sha": os.environ.get("PYCHESS_PR_MERGE_PARENT_BASE_SHA"),
        "pr_merge_parent_head_sha": os.environ.get("PYCHESS_PR_MERGE_PARENT_HEAD_SHA"),
        "pr_merge_verified": os.environ.get("PYCHESS_PR_MERGE_VERIFIED") == "true",
        "tested_ref_kind": os.environ.get("PYCHESS_TESTED_REF_KIND"),
        "pr_number": os.environ.get("PYCHESS_PR_NUMBER"),
        "pr_metadata_source": os.environ.get("PYCHESS_PR_METADATA_SOURCE"),
        "fen": position_with_reversible_history().to_fen(),
        "history_uci": list(HISTORY),
        "history_length": len(HISTORY) + 1,
        "halfmove_clock": len(HISTORY),
        "depth": DEPTH,
        "repeats": REPEATS,
        "results": summary,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
