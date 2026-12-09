#!/usr/bin/env python3
"""Repeatable fixed-depth search benchmark for transposition-key changes."""
from __future__ import annotations

import json
import os
import statistics
import time

from pychess_engine.position import Position, move_to_uci
from pychess_engine.search import Searcher
from pychess_engine.tt import TranspositionTable

FEN = "r1bq1rk1/ppp1bppp/2np1n2/2b1p3/2B1P3/2NP1N2/PPP2PPP/R1BQ1RK1 w - - 0 8"
DEPTH = 5
REPEATS = 5


def main() -> None:
    samples = []
    for _ in range(REPEATS):
        searcher = Searcher(Position(FEN), TranspositionTable(16), movetime=60.0)
        started = time.perf_counter()
        best, _pv = searcher.search_with_pv(DEPTH, silent=True)
        elapsed = max(time.perf_counter() - started, 1e-9)
        samples.append({
            "nodes": searcher.nodes,
            "elapsed_seconds": round(elapsed, 6),
            "nps": round(searcher.nodes / elapsed),
            "bestmove": move_to_uci(best) if best is not None else None,
        })
    print("TT_HISTORY_BENCHMARK=" + json.dumps({
        "event_sha": os.environ.get("GITHUB_SHA"),
        "fen": FEN,
        "depth": DEPTH,
        "repeats": REPEATS,
        "median_nodes": statistics.median(sample["nodes"] for sample in samples),
        "median_nps": round(statistics.median(sample["nps"] for sample in samples)),
        "samples": samples,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
