#!/usr/bin/env python3
"""Compare legacy multiset and ordered-history TT keys on one fixed search."""
from __future__ import annotations

from collections import Counter
import json
import os
from pathlib import Path
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pychess_engine import search as search_module
from pychess_engine.position import Position, move_to_uci
from pychess_engine.search import Searcher
from pychess_engine.tt import TranspositionTable

FEN = "r1bq1rk1/ppp1bppp/2np1n2/2b1p3/2B1P3/2NP1N2/PPP2PPP/R1BQ1RK1 w - - 0 8"
DEPTH = 5
REPEATS = 5


def legacy_transposition_key(pos, ply=0):
    """Exact pre-change multiset key, retained only for controlled benchmarking."""
    mask = (1 << 64) - 1
    rule50 = min(max(pos.halfmove, 0), len(search_module.Z_RULE50) - 1)
    max_back = min(
        max(0, len(pos.history) - 1 - pos.rep_floor),
        max(0, pos.halfmove),
    )
    start = max(0, len(pos.history) - 1 - max_back)
    prior = pos.history[start:-1]
    context = 0
    if prior:
        for board_hash, count in sorted(Counter(prior).items()):
            context ^= search_module._mix_history_word(
                (int(board_hash) ^ ((int(count) & 0xFFFF) << 48)) & mask
            )
        context = search_module._mix_history_word(context)
    return pos.hash ^ search_module.Z_RULE50[rule50] ^ context


def main() -> None:
    ordered_key = search_module.transposition_key
    methods = {
        "legacy_multiset": legacy_transposition_key,
        "ordered_ply_aware": ordered_key,
    }
    samples = {name: [] for name in methods}
    try:
        for iteration in range(REPEATS):
            order = list(methods.items())
            if iteration % 2:
                order.reverse()
            for name, key_function in order:
                search_module.transposition_key = key_function
                searcher = Searcher(
                    Position(FEN), TranspositionTable(16), movetime=60.0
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
        "event_sha": os.environ.get("PYCHESS_EVENT_SHA") or os.environ.get("GITHUB_SHA"),
        "checked_out_sha": os.environ.get("PYCHESS_CHECKED_OUT_SHA"),
        "pr_head_sha": os.environ.get("PYCHESS_PR_HEAD_SHA"),
        "pr_merge_sha": os.environ.get("PYCHESS_PR_MERGE_SHA"),
        "pr_number": os.environ.get("PYCHESS_PR_NUMBER"),
        "pr_metadata_source": os.environ.get("PYCHESS_PR_METADATA_SOURCE"),
        "fen": FEN,
        "depth": DEPTH,
        "repeats": REPEATS,
        "results": summary,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
