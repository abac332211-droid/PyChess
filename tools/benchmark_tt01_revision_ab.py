#!/usr/bin/env python3
"""Paired, isolated TT-01 baseline-vs-candidate benchmark.

The same driver is used for both immutable source checkouts. Each search runs
in a fresh Python process, with alternating A/B order and a fresh 16 MiB TT.
"""
from __future__ import annotations
import copy, json, os, platform, statistics, subprocess, sys, time
from pathlib import Path

BASE_SHA = "95bb9f9b410936c8c9e6b946f543bb3a00e92faf"
CANDIDATE_SHA = "7b7243f0a6949306ee4e0ece2c7350bbe050ecbb"
REPEATS = 2
HASH_MB = 16
MOVETIME_SECONDS = 90
POSITIONS = [
    ("starting-position", "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"),
    ("kiwipete", "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1"),
]

def worker():
    import io
    from pychess_engine.position import Position, move_to_uci
    from pychess_engine.search import Searcher
    from pychess_engine.tt import TranspositionTable, ENTRY_BYTES

    root = os.environ["PYCHESS_SOURCE_ROOT"]
    expected = os.environ["PYCHESS_EXPECTED_SHA"]
    actual = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    if actual != expected:
        raise RuntimeError(f"checkout SHA mismatch: expected {expected}, got {actual}")

    class TrackingSearcher(Searcher):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.completed_depth = 0
        def _print_info(self, depth, pvs):
            super()._print_info(depth, pvs)
            self.completed_depth = max(self.completed_depth, depth)

    fen = os.environ["PYCHESS_FEN"]
    depth = int(os.environ["PYCHESS_DEPTH"])
    label = os.environ["PYCHESS_LABEL"]
    position = Position(fen, strict_fen=True)
    before = copy.deepcopy(position.__dict__)
    table = TranspositionTable(HASH_MB)
    stream = io.StringIO()
    searcher = TrackingSearcher(position, table, movetime=MOVETIME_SECONDS, output_stream=stream)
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
            legal = position.legal_moves()
            if move not in legal:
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
        "label": label, "sha": actual, "fen": fen, "requested_depth": depth,
        "completed_depth": searcher.completed_depth,
        "completed_requested_depth": searcher.completed_depth == depth,
        "bestmove": move_to_uci(best), "score": searcher.prev_score,
        "pv": pv_uci, "pv_legal": True, "position_restored": restored,
        "nodes": searcher.nodes, "elapsed_seconds": elapsed,
        "nps": searcher.nodes / elapsed if elapsed > 0 else None,
        "hash_mb": HASH_MB, "tt_entries": table.size, "entry_bytes": ENTRY_BYTES,
        "movetime_seconds": MOVETIME_SECONDS,
        "python": sys.version, "platform": platform.platform(),
    }, sort_keys=True))

def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        worker()
        return

    driver_root = Path(os.environ["PYCHESS_WORKSPACE_ROOT"]).resolve()
    rows = []
    failures = []
    for position_name, fen in POSITIONS:
        for depth in (5, 6, 7, 8):
            for repetition in range(REPEATS):
                order = [("baseline", BASE_SHA, "base"), ("candidate", CANDIDATE_SHA, "candidate")]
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
                    proc = subprocess.run(
                        [sys.executable, __file__, "--worker"],
                        env=env, text=True, capture_output=True, timeout=MOVETIME_SECONDS + 180
                    )
                    if proc.returncode != 0:
                        failures.append({
                            "position": position_name, "depth": depth,
                            "repetition": repetition, "label": label,
                            "returncode": proc.returncode, "stderr": proc.stderr[-4000:],
                            "stdout": proc.stdout[-2000:],
                        })
                        continue
                    try:
                        row = json.loads(proc.stdout.strip().splitlines()[-1])
                        row.update({"position": position_name, "repetition": repetition})
                        rows.append(row)
                    except Exception as exc:
                        failures.append({"position": position_name, "depth": depth,
                            "repetition": repetition, "label": label,
                            "error": f"could not parse worker output: {exc}",
                            "stdout": proc.stdout[-4000:]})

    summary = {}
    for position_name, _fen in POSITIONS:
        for depth in (5, 6, 7, 8):
            key = f"{position_name}/depth-{depth}"
            summary[key] = {}
            for label in ("baseline", "candidate"):
                subset = [r for r in rows if r["position"] == position_name
                          and r["requested_depth"] == depth and r["label"] == label]
                summary[key][label] = {
                    "samples": len(subset),
                    "completed_depth_samples": sum(r["completed_requested_depth"] for r in subset),
                    "median_nodes": statistics.median([r["nodes"] for r in subset]) if subset else None,
                    "median_elapsed_seconds": statistics.median([r["elapsed_seconds"] for r in subset]) if subset else None,
                    "median_nps": round(statistics.median([r["nps"] for r in subset])) if subset else None,
                }
    output = {
        "benchmark": "TT-01 baseline-vs-candidate",
        "baseline_sha": BASE_SHA, "candidate_sha": CANDIDATE_SHA,
        "python": sys.version, "platform": platform.platform(),
        "hash_mb": HASH_MB, "movetime_seconds": MOVETIME_SECONDS,
        "repeats": REPEATS, "depths": [5, 6, 7, 8],
        "positions": [{"name": n, "fen": f} for n, f in POSITIONS],
        "results": rows, "summary": summary, "failures": failures,
        "valid": not failures and len(rows) == len(POSITIONS) * 4 * REPEATS * 2,
    }
    out = driver_root / f"tt01-ab-{sys.version_info.major}.{sys.version_info.minor}.json"
    out.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"artifact": str(out), "valid": output["valid"],
                      "samples": len(rows), "failures": len(failures),
                      "summary": summary}, indent=2, sort_keys=True))
    if not output["valid"]:
        raise SystemExit(1)

if __name__ == "__main__":
    main()
