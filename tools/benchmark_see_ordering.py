#!/usr/bin/env python3
"""Paired benchmark of legacy MVV-LVA and SEE-based capture ordering."""
from __future__ import annotations

import json
import os
import statistics
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pychess_engine import eval as eval_mod
from pychess_engine.position import Position, move_to_uci, uci_to_move
from pychess_engine.search import Searcher
from pychess_engine.tt import TranspositionTable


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


def legacy_mvv_lva(self, move, ply, tt_move):
    """The pre-SEE scoring formula, retained only as a benchmark baseline."""
    if move == tt_move:
        return 1000000
    values = eval_mod.CURRENT_VALUES_MG
    board = self.pos.board
    frm, to, promo = move
    if promo:
        return 900000 + values[promo.upper()]
    victim = board[to]
    if victim != "." and victim.upper() != "K":
        return 800000 + 100 * values[victim.upper()] - values[board[frm].upper()]
    if board[frm].upper() == "P" and to == self.pos.ep:
        return 800000 + 100 * values["P"] - values["P"]
    if self.config.use_killers_history and ply < len(self.killers):
        if move == self.killers[ply][0]:
            return 700000
        if move == self.killers[ply][1]:
            return 699000
    return self.history[frm][to] if self.config.use_killers_history else 0


def run_one(position_moves):
    pos = build_position(position_moves)
    searcher = Searcher(pos, TranspositionTable(16), movetime=60.0)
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
    see_scorer = Searcher._score_move
    methods = {
        "legacy_mvv_lva": legacy_mvv_lva,
        "selective_see_ordering": see_scorer,
    }
    results = {}
    try:
        for name, history in GAMES.items():
            samples = {method: [] for method in methods}
            for repeat in range(REPEATS):
                order = list(methods.items())
                if repeat % 2:
                    order.reverse()
                for method_name, scorer in order:
                    Searcher._score_move = scorer
                    samples[method_name].append(run_one(history))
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
    finally:
        Searcher._score_move = see_scorer

    print("SEE_ORDERING_BENCHMARK=" + json.dumps({
        "event_sha": os.environ.get("GITHUB_SHA"),
        "depth": DEPTH,
        "repeats": REPEATS,
        "positions": {name: list(history) for name, history in GAMES.items()},
        "results": results,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
