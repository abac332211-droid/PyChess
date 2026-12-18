#!/usr/bin/env python3
"""A/B benchmark for cached king-square lookup versus the former board scan."""
from __future__ import annotations

import argparse
import io
import json
import os
import platform
import statistics
import time
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pychess_engine.position import Position, move_to_uci
from pychess_engine.search import Searcher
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
)


def legacy_find_king(position: Position, is_white: bool):
    """The pre-optimization implementation, retained only for A/B measurement."""
    try:
        return position.board.index("K" if is_white else "k")
    except ValueError:
        return None


def run_trial(fen: str, lookup: str, depth: int, hash_mb: int) -> dict:
    original = Position.find_king
    Position.find_king = original if lookup == "cached" else legacy_find_king
    try:
        position = Position(fen)
        output = io.StringIO()
        searcher = Searcher(
            position, TranspositionTable(hash_mb),
            movetime=120.0, output_stream=output,
        )
        started = time.perf_counter()
        best, pv = searcher.search_with_pv(max_depth=depth, silent=False)
        elapsed = max(time.perf_counter() - started, 1e-9)
        completed_depths = []
        for line in output.getvalue().splitlines():
            tokens = line.split()
            if tokens and tokens[0] == "info" and "depth" in tokens:
                try:
                    completed_depths.append(int(tokens[tokens.index("depth") + 1]))
                except (ValueError, IndexError):
                    continue
        completed_depth = max(completed_depths, default=0)
        if searcher.stop or best is None or not pv or completed_depth < depth:
            raise RuntimeError(
                f"{lookup} lookup did not complete depth {depth}: "
                f"completed_depth={completed_depth}, stop={searcher.stop}, "
                f"nodes={searcher.nodes}"
            )
        return {
            "lookup": lookup,
            "completed_depth": completed_depth,
            "nodes": searcher.nodes,
            "elapsed_seconds": round(elapsed, 6),
            "nps": round(searcher.nodes / elapsed),
            "bestmove": move_to_uci(best),
            "score": searcher.prev_score,
            "pv": [move_to_uci(move) for move in pv],
        }
    finally:
        Position.find_king = original


def summarize(rows: list[dict]) -> dict:
    grouped = {
        name: [row for row in rows if row["lookup"] == name]
        for name in ("legacy-index", "cached")
    }
    summary = {}
    for name, samples in grouped.items():
        if not samples:
            raise ValueError(f"Missing benchmark samples for {name}")
        summary[name] = {
            "trials": len(samples),
            "median_elapsed_seconds": round(
                statistics.median(row["elapsed_seconds"] for row in samples), 6
            ),
            "median_nodes": int(
                statistics.median(row["nodes"] for row in samples)
            ),
            "median_nps": int(
                statistics.median(row["nps"] for row in samples)
            ),
        }
    legacy_nps = summary["legacy-index"]["median_nps"]
    cached_nps = summary["cached"]["median_nps"]
    summary["speedup_percent"] = round(
        (cached_nps / legacy_nps - 1.0) * 100.0, 2
    ) if legacy_nps else None
    return summary


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--depth", type=int, default=5)
    parser.add_argument("--repetitions", type=int, default=5)
    parser.add_argument("--hash-mb", type=int, default=32)
    parser.add_argument(
        "--output", type=Path,
        default=ROOT / "artifacts/king-square-cache-benchmark.json",
    )
    args = parser.parse_args()
    if not 1 <= args.depth <= 8:
        parser.error("--depth must be from 1 through 8")
    if not 1 <= args.repetitions <= 20:
        parser.error("--repetitions must be from 1 through 20")
    if not 1 <= args.hash_mb <= 4096:
        parser.error("--hash-mb must be from 1 through 4096")
    return args


def main() -> int:
    args = parse_args()
    report = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "event_sha": os.environ.get("GITHUB_SHA"),
        "depth": args.depth,
        "repetitions": args.repetitions,
        "hash_mb": args.hash_mb,
        "positions": [],
    }

    for name, fen in POSITIONS:
        samples = {"legacy-index": [], "cached": []}
        for repetition in range(args.repetitions):
            order = ("legacy-index", "cached")
            if repetition % 2:
                order = tuple(reversed(order))
            for lookup in order:
                sample = run_trial(fen, lookup, args.depth, args.hash_mb)
                samples[lookup].append(sample)

            legacy = samples["legacy-index"][-1]
            cached = samples["cached"][-1]
            for key in ("completed_depth", "nodes", "bestmove", "score", "pv"):
                if legacy[key] != cached[key]:
                    raise AssertionError(
                        f"{name}: search result changed between lookup paths "
                        f"for {key}: {legacy[key]!r} != {cached[key]!r}"
                    )

        rows = samples["legacy-index"] + samples["cached"]
        report["positions"].append({
            "name": name,
            "fen": fen,
            "summary": summarize(rows),
            "samples": samples,
            "search_results_identical": True,
        })

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print("KING_SQUARE_CACHE_BENCHMARK=" + json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
