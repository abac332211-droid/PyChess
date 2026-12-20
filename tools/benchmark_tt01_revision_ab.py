#!/usr/bin/env python3
"""Paired, isolated TT-01 baseline-vs-candidate benchmark."""
from __future__ import annotations

import copy
import json
import os
import platform
import statistics
import subprocess
import sys
import time
from pathlib import Path

BASE_SHA = "95bb9f9b410936c8c9e6b946f543bb3a00e92faf"
CANDIDATE_SHA = "7b7243f0a6949306ee4e0ece2c7350bbe050ecbb"
REPEATS = 5
HASH_MB = 16
MOVETIME_SECONDS = 300
DEPTHS = (5, 6, 7, 8)
POSITIONS = {
    "starting-position": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
    "kiwipete": "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
}


def worker():
    import io
    from pychess_engine.position import Position, move_to_uci
    from pychess_engine.search import Searcher
    from pychess_engine.tt import TranspositionTable, ENTRY_BYTES

    root = os.environ["PYCHESS_SOURCE_ROOT"]
    expected = os.environ["PYCHESS_EXPECTED_SHA"]
    actual = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=root, text=True
    ).strip()
    if actual != expected:
        raise RuntimeError(f"checkout SHA mismatch: expected {expected}, got {actual}")

    fen = os.environ["PYCHESS_FEN"]
    depth = int(os.environ["PYCHESS_DEPTH"])
    label = os.environ["PYCHESS_LABEL"]
    position = Position(fen, strict_fen=True)
    before = copy.deepcopy(position.__dict__)
    table = TranspositionTable(HASH_MB)
    stream = io.StringIO()

    class TrackingSearcher(Searcher):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.completed_depth = 0

        def _print_info(self, current_depth, pvs):
            super()._print_info(current_depth, pvs)
            self.completed_depth = max(self.completed_depth, current_depth)

    searcher = TrackingSearcher(
        position, table, movetime=MOVETIME_SECONDS, output_stream=stream
    )
    started = time.perf_counter()
    best, pv = searcher.search_with_pv(max_depth=depth, silent=False)
    elapsed = time.perf_counter() - started

    legal_root = position.legal_moves()
    if best is None or best not in legal_root:
        raise RuntimeError("search returned no legal root best move")
    if not pv or pv[0] != best:
        raise RuntimeError("PV is empty or does not begin with root best move")

    pv_uci = []
    undos = []
    try:
        for move in pv:
            if move not in position.legal_moves():
                raise RuntimeError(f"illegal PV continuation: {move_to_uci(move)}")
            pv_uci.append(move_to_uci(move))
            undos.append((move, position.make_move(move)))
    finally:
        while undos:
            move, undo = undos.pop()
            position.unmake_move(move, undo)

    restored = position.__dict__ == before
    if not restored:
        raise RuntimeError("position state changed after search/PV validation")

    print(json.dumps({
        "label": label,
        "sha": actual,
        "fen": fen,
        "requested_depth": depth,
        "completed_depth": searcher.completed_depth,
        "completed_requested_depth": searcher.completed_depth == depth,
        "bestmove": move_to_uci(best),
        "score": searcher.prev_score,
        "pv": pv_uci,
        "pv_legal": True,
        "position_restored": restored,
        "nodes": searcher.nodes,
        "elapsed_seconds": elapsed,
        "nps": searcher.nodes / elapsed if elapsed > 0 else None,
        "hash_mb": HASH_MB,
        "tt_entries": table.size,
        "entry_bytes": ENTRY_BYTES,
        "movetime_seconds": MOVETIME_SECONDS,
        "python": sys.version,
        "platform": platform.platform(),
    }, sort_keys=True))


def median_absolute_deviation(values):
    if not values:
        return None
    center = statistics.median(values)
    return statistics.median([abs(value - center) for value in values])


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        worker()
        return

    driver_root = Path(os.environ["PYCHESS_WORKSPACE_ROOT"]).resolve()
    position_name = os.environ["TT01_POSITION"]
    if position_name not in POSITIONS:
        raise RuntimeError(f"unsupported TT01_POSITION: {position_name}")
    fen = POSITIONS[position_name]

    rows = []
    failures = []
    for depth in DEPTHS:
        for repetition in range(REPEATS):
            order = [
                ("baseline", BASE_SHA, "base"),
                ("candidate", CANDIDATE_SHA, "candidate"),
            ]
            if repetition % 2:
                order.reverse()
            for label, sha, directory in order:
                env = os.environ.copy()
                env["PYCHESS_SOURCE_ROOT"] = str(driver_root / directory)
                env["PYCHESS_EXPECTED_SHA"] = sha
                env["PYCHESS_FEN"] = fen
                env["PYCHESS_DEPTH"] = str(depth)
                env["PYCHESS_LABEL"] = label
                env["PYTHONPATH"] = str(driver_root / directory)
                try:
                    proc = subprocess.run(
                        [sys.executable, __file__, "--worker"],
                        env=env,
                        text=True,
                        capture_output=True,
                        timeout=MOVETIME_SECONDS + 120,
                    )
                except subprocess.TimeoutExpired as exc:
                    failures.append({
                        "position": position_name,
                        "depth": depth,
                        "repetition": repetition,
                        "label": label,
                        "error": f"worker process exceeded {MOVETIME_SECONDS + 120}s",
                        "stdout": (exc.stdout or "")[-2000:],
                        "stderr": (exc.stderr or "")[-4000:],
                    })
                    continue
                if proc.returncode != 0:
                    failures.append({
                        "position": position_name,
                        "depth": depth,
                        "repetition": repetition,
                        "label": label,
                        "returncode": proc.returncode,
                        "stderr": proc.stderr[-4000:],
                        "stdout": proc.stdout[-2000:],
                    })
                    continue
                try:
                    row = json.loads(proc.stdout.strip().splitlines()[-1])
                    row.update({
                        "position": position_name,
                        "repetition": repetition,
                    })
                    rows.append(row)
                except Exception as exc:
                    failures.append({
                        "position": position_name,
                        "depth": depth,
                        "repetition": repetition,
                        "label": label,
                        "error": f"could not parse worker output: {exc}",
                        "stdout": proc.stdout[-4000:],
                    })

    summary = {}
    paired_checks = []
    for depth in DEPTHS:
        key = f"{position_name}/depth-{depth}"
        summary[key] = {}
        for label in ("baseline", "candidate"):
            subset = [
                row for row in rows
                if row["requested_depth"] == depth and row["label"] == label
            ]
            elapsed = [row["elapsed_seconds"] for row in subset]
            nps = [row["nps"] for row in subset]
            nodes = [row["nodes"] for row in subset]
            summary[key][label] = {
                "samples": len(subset),
                "completed_depth_samples": sum(
                    row["completed_requested_depth"] for row in subset
                ),
                "median_nodes": statistics.median(nodes) if nodes else None,
                "median_elapsed_seconds": statistics.median(elapsed) if elapsed else None,
                "elapsed_min_seconds": min(elapsed) if elapsed else None,
                "elapsed_max_seconds": max(elapsed) if elapsed else None,
                "elapsed_mad_seconds": median_absolute_deviation(elapsed),
                "median_nps": round(statistics.median(nps)) if nps else None,
                "nps_mad": round(median_absolute_deviation(nps)) if nps else None,
            }

        for repetition in range(REPEATS):
            pair = {
                label: next((
                    row for row in rows
                    if row["requested_depth"] == depth
                    and row["repetition"] == repetition
                    and row["label"] == label
                ), None)
                for label in ("baseline", "candidate")
            }
            a, b = pair["baseline"], pair["candidate"]
            matched = bool(a and b)
            checks = {
                "both_samples_present": matched,
                "both_reached_requested_depth": bool(
                    matched and a["completed_requested_depth"]
                    and b["completed_requested_depth"]
                ),
                "same_score": bool(matched and a["score"] == b["score"]),
                "same_bestmove": bool(matched and a["bestmove"] == b["bestmove"]),
                "same_pv": bool(matched and a["pv"] == b["pv"]),
                "same_nodes": bool(matched and a["nodes"] == b["nodes"]),
            }
            paired_checks.append({
                "position": position_name,
                "depth": depth,
                "repetition": repetition,
                **checks,
                "matches_required_behavior": all(
                    checks[name] for name in (
                        "both_samples_present",
                        "both_reached_requested_depth",
                        "same_score",
                        "same_bestmove",
                        "same_pv",
                    )
                ),
            })

    expected_rows = len(DEPTHS) * REPEATS * 2
    all_full_depth = (
        len(rows) == expected_rows
        and all(row["completed_requested_depth"] for row in rows)
    )
    all_paired_checks = all(
        item["matches_required_behavior"] for item in paired_checks
    ) and len(paired_checks) == len(DEPTHS) * REPEATS

    output = {
        "benchmark": "TT-01 baseline-vs-candidate",
        "baseline_sha": BASE_SHA,
        "candidate_sha": CANDIDATE_SHA,
        "python": sys.version,
        "platform": platform.platform(),
        "position": position_name,
        "fen": fen,
        "hash_mb": HASH_MB,
        "movetime_seconds": MOVETIME_SECONDS,
        "repeats": REPEATS,
        "depths": list(DEPTHS),
        "results": rows,
        "summary": summary,
        "paired_checks": paired_checks,
        "all_requested_depths_completed": all_full_depth,
        "all_paired_behavior_matches": all_paired_checks,
        "failures": failures,
        "valid": (
            not failures and all_full_depth and all_paired_checks
            and len(rows) == expected_rows
        ),
    }
    out = driver_root / (
        f"tt01-ab-python-{sys.version_info.major}.{sys.version_info.minor}"
        f"-{position_name}.json"
    )
    out.write_text(
        json.dumps(output, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "artifact": str(out),
        "valid": output["valid"],
        "samples": len(rows),
        "failures": len(failures),
        "all_requested_depths_completed": all_full_depth,
        "all_paired_behavior_matches": all_paired_checks,
        "summary": summary,
    }, indent=2, sort_keys=True))
    if not output["valid"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
