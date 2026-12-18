#!/usr/bin/env python3
"""Controlled A/B benchmark for legacy versus reused-legal-move quiescence."""
import argparse
import json
import statistics
import sys
import time
from pathlib import Path
from unittest.mock import patch

# Executing a script by path sets sys.path[0] to tools/, not the repo root.
# Add the repository root explicitly so package imports work in CI and locally.
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pychess_engine.position import Position
from pychess_engine.search import Searcher
from pychess_engine.tt import TranspositionTable


POSITIONS = {
    # Standard Kiwipete and a checking capture force meaningful quiescence work.
    "kiwipete": "r3k2r/p1ppqpb1/bn2pnp1/2pP4/1p2P3/2N2N2/PPQBBPPP/R3K2R w KQkq - 0 1",
    "opening": "r1bqk2r/pppp1ppp/2n2n2/2b1p3/2B1P3/2P2N2/PP1P1PPP/RNBQK2R w KQkq - 0 1",
    "middlegame": "r3k2r/ppp2ppp/2n1bn2/3pp3/3PP3/2N1BN2/PPP2PPP/R3K2R w KQkq - 0 1",
    "checking_capture": "4k3/8/8/8/3q4/4R3/8/4K3 b - - 0 1",
}


def run_once(fen, legacy):
    pos = Position(fen)
    searcher = Searcher(pos, TranspositionTable(1))
    start = time.perf_counter()
    if legacy:
        with patch(
            "pychess_engine.search._quiescence_moves",
            side_effect=lambda position, _legal: position.legal_moves(True),
        ):
            score = searcher.quiesce(-10**9, 10**9, 0)
    else:
        score = searcher.quiesce(-10**9, 10**9, 0)
    elapsed = time.perf_counter() - start
    return score, searcher.nodes, elapsed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repetitions", type=int, default=7)
    parser.add_argument("--output", default="")
    args = parser.parse_args()
    if args.repetitions < 3:
        parser.error("--repetitions must be at least 3")

    report = {"benchmark": "quiescence-legacy-vs-reused-legal-moves",
              "repetitions": args.repetitions, "positions": []}
    for name, fen in POSITIONS.items():
        samples = {"legacy": [], "reused": []}
        scores = {"legacy": [], "reused": []}
        nodes = {"legacy": [], "reused": []}
        # Alternate execution order to reduce systematic warm-up/order bias.
        for trial in range(args.repetitions):
            order = ("legacy", "reused") if trial % 2 == 0 else ("reused", "legacy")
            for mode in order:
                score, node_count, elapsed = run_once(fen, mode == "legacy")
                scores[mode].append(score)
                nodes[mode].append(node_count)
                samples[mode].append(elapsed)
        if scores["legacy"] != scores["reused"]:
            raise SystemExit(f"Score mismatch for {name}: {scores}")
        legacy_time = statistics.median(samples["legacy"])
        reused_time = statistics.median(samples["reused"])
        legacy_nodes = statistics.median(nodes["legacy"])
        reused_nodes = statistics.median(nodes["reused"])
        report["positions"].append({
            "name": name, "fen": fen, "score": scores["legacy"][0],
            "legacy": {"median_seconds": legacy_time, "median_nodes": legacy_nodes,
                       "median_nps": legacy_nodes / legacy_time if legacy_time else None},
            "reused": {"median_seconds": reused_time, "median_nodes": reused_nodes,
                       "median_nps": reused_nodes / reused_time if reused_time else None},
            "elapsed_change_percent": ((legacy_time / reused_time) - 1.0) * 100.0
                                      if reused_time else None,
            "scores_identical": True,
            "raw_trials": [
                {
                    "trial": index + 1,
                    "legacy_score": scores["legacy"][index],
                    "reused_score": scores["reused"][index],
                    "legacy_seconds": samples["legacy"][index],
                    "reused_seconds": samples["reused"][index],
                    "legacy_nodes": nodes["legacy"][index],
                    "reused_nodes": nodes["reused"][index],
                }
                for index in range(args.repetitions)
            ],
        })
    rendered = json.dumps(report, indent=2, sort_keys=True)
    print(rendered)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as output:
            output.write(rendered + "\n")


if __name__ == "__main__":
    main()
