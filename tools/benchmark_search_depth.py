#!/usr/bin/env python3
"""Measure cold-start UCI search cost at depths 5-8.

Two workloads are measured independently:
  * best: one full-position PV (MultiPV=1, no root restriction);
  * multipv: every legal move of one selected piece (searchmoves + MultiPV=N).

Each trial receives a fresh engine process and hash table so results at deeper
levels are not warmed by an earlier depth.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import platform
import queue
import re
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pychess_engine.position import Position, move_to_uci


DEFAULT_POSITIONS = [
    {
        "name": "opening-start",
        "fen": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
        "square": "e2",
        "description": "Opening position; selected pawn has a small MultiPV set.",
    },
    {
        "name": "kiwipete-middlegame",
        "fen": "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
        "square": "f3",
        "description": "High-branching middlegame; selected queen exercises larger MultiPV.",
    },
]


def parse_info_line(line: str) -> dict | None:
    """Parse the stable UCI fields emitted by this engine's info lines."""
    tokens = line.split()
    if not tokens or tokens[0] != "info" or "depth" not in tokens:
        return None
    try:
        depth = int(tokens[tokens.index("depth") + 1])
        multipv = int(tokens[tokens.index("multipv") + 1]) if "multipv" in tokens else 1
        score_index = tokens.index("score")
        score_kind = tokens[score_index + 1]
        score_value = int(tokens[score_index + 2])
        if depth < 1 or multipv < 1 or score_kind not in {"cp", "mate"}:
            return None

        def integer_field(name: str) -> int | None:
            if name not in tokens:
                return None
            value = int(tokens[tokens.index(name) + 1])
            return value if value >= 0 else None

        pv_index = tokens.index("pv") if "pv" in tokens else len(tokens)
        return {
            "depth": depth,
            "multipv": multipv,
            "score": {"kind": score_kind, "value": score_value},
            "nodes": integer_field("nodes"),
            "nps": integer_field("nps"),
            "time_ms": integer_field("time"),
            "pv": tokens[pv_index + 1:] if pv_index < len(tokens) else [],
        }
    except (ValueError, IndexError):
        return None


def square_index(square: str) -> int:
    if not isinstance(square, str) or re.fullmatch(r"[a-h][1-8]", square) is None:
        raise ValueError(f"Invalid square: {square!r}")
    file_index = ord(square[0]) - ord("a")
    rank_index = int(square[1])
    return (8 - rank_index) * 8 + file_index


def load_positions(path: Path | None) -> list[dict]:
    if path is None:
        positions = DEFAULT_POSITIONS
    else:
        positions = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(positions, list) or not positions:
        raise ValueError("Positions JSON must be a non-empty array")

    validated = []
    names = set()
    for item in positions:
        if not isinstance(item, dict):
            raise ValueError("Each position must be a JSON object")
        name, fen, square = item.get("name"), item.get("fen"), item.get("square")
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError("Position names must be non-empty and unique")
        if not isinstance(fen, str) or not fen.strip():
            raise ValueError(f"Position {name!r} needs a FEN string")
        square_index(square)
        position = Position(fen, strict_fen=True)
        root_moves = [
            move for move in position.legal_moves()
            if move[0] == square_index(square)
        ]
        if not root_moves:
            raise ValueError(f"Position {name!r}: {square} has no legal moves")
        if len(root_moves) > 64:
            raise ValueError(f"Position {name!r}: selected-piece MultiPV exceeds 64")
        names.add(name)
        validated.append({
            "name": name,
            "fen": fen,
            "square": square,
            "description": str(item.get("description", "")),
            "root_moves": [move_to_uci(move) for move in root_moves],
            "legal_root_move_count": len(root_moves),
        })
    return validated


class UciSession:
    """One isolated UCI engine process with a dedicated stdout reader."""

    def __init__(self, timeout_seconds: float, hash_mb: int):
        self.timeout_seconds = timeout_seconds
        self.lines: queue.Queue[str | None] = queue.Queue()
        self.process = subprocess.Popen(
            [sys.executable, "-u", str(ROOT / "engine.py")],
            cwd=str(ROOT),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )
        self.reader = threading.Thread(target=self._read_stdout, daemon=True)
        self.reader.start()
        try:
            self._send("uci")
            self._wait_for_exact("uciok", min(timeout_seconds, 15.0))
            self._send(f"setoption name Hash value {hash_mb}")
            self._send("setoption name Threads value 1")
            self._send("setoption name OwnBook value false")
            self._send("isready")
            self._wait_for_exact("readyok", min(timeout_seconds, 15.0))
        except Exception:
            self.close()
            raise

    def _read_stdout(self):
        try:
            assert self.process.stdout is not None
            for line in self.process.stdout:
                self.lines.put(line.rstrip("\r\n"))
        finally:
            self.lines.put(None)

    def _send(self, command: str):
        if self.process.poll() is not None or self.process.stdin is None:
            raise RuntimeError("UCI engine exited before receiving a command")
        self.process.stdin.write(command + "\n")
        self.process.stdin.flush()

    def _next_line(self, timeout: float) -> str:
        try:
            line = self.lines.get(timeout=max(0.0, timeout))
        except queue.Empty as exc:
            raise TimeoutError("Timed out waiting for UCI output") from exc
        if line is None:
            raise RuntimeError("UCI engine closed stdout unexpectedly")
        return line

    def _wait_for_exact(self, expected: str, timeout: float):
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"Timed out waiting for UCI {expected}")
            if self._next_line(remaining) == expected:
                return

    def search(
        self,
        fen: str,
        depth: int,
        multipv: int,
        searchmoves: list[str] | None,
    ) -> dict:
        self._send(f"setoption name MultiPV value {multipv}")
        self._send("isready")
        self._wait_for_exact("readyok", min(self.timeout_seconds, 15.0))
        self._send("position fen " + fen)
        command = f"go depth {depth}"
        if searchmoves is not None:
            command += " searchmoves " + " ".join(searchmoves)

        start = time.monotonic()
        deadline = start + self.timeout_seconds
        timed_out = False
        stop_deadline = None
        by_depth: dict[int, dict[int, dict]] = {}
        bestmove = None

        self._send(command)
        while bestmove is None:
            now = time.monotonic()
            if not timed_out and now >= deadline:
                timed_out = True
                stop_deadline = now + 3.0
                self._send("stop")
            if timed_out and stop_deadline is not None and now >= stop_deadline:
                raise TimeoutError("Engine did not return bestmove after stop")
            wait_until = stop_deadline if timed_out else deadline
            try:
                line = self._next_line(min(0.25, max(0.01, wait_until - now)))
            except TimeoutError:
                continue
            if line.startswith("info "):
                parsed = parse_info_line(line)
                if parsed is not None and parsed["multipv"] <= multipv:
                    by_depth.setdefault(parsed["depth"], {})[parsed["multipv"]] = parsed
            elif line.startswith("bestmove "):
                parts = line.split()
                bestmove = parts[1] if len(parts) > 1 else "0000"

        elapsed = time.monotonic() - start
        complete_depths = [
            candidate_depth
            for candidate_depth, rows in by_depth.items()
            if set(rows) == set(range(1, multipv + 1))
        ]
        actual_depth = max(complete_depths, default=0)
        primary = by_depth.get(actual_depth, {}).get(1, {})
        return {
            "requested_depth": depth,
            "actual_depth": actual_depth,
            "completed": actual_depth == depth and not timed_out,
            "timed_out": timed_out,
            "elapsed_seconds": round(elapsed, 4),
            "nodes": primary.get("nodes"),
            "nps": primary.get("nps"),
            "engine_time_ms": primary.get("time_ms"),
            "score": primary.get("score"),
            "pv": primary.get("pv", []),
            "bestmove": bestmove,
            "multipv": multipv,
            "completed_multipv_lines": len(by_depth.get(actual_depth, {})),
        }

    def close(self):
        if self.process.poll() is None:
            try:
                self._send("quit")
            except (OSError, RuntimeError):
                pass
            try:
                self.process.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                try:
                    self.process.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=1.0)

        # Let the reader observe EOF before closing its stream. Never close a
        # TextIOWrapper from another thread while readline() may hold its lock.
        self.reader.join(timeout=2.0)
        if not self.reader.is_alive() and self.process.stdout is not None:
            try:
                self.process.stdout.close()
            except (OSError, ValueError):
                pass
        if self.process.stdin is not None:
            try:
                self.process.stdin.close()
            except (OSError, ValueError):
                pass


def run_trial(
    case: dict,
    mode: str,
    depth: int,
    repetition: int,
    timeout_seconds: float,
    hash_mb: int,
) -> dict:
    multipv = 1 if mode == "best" else case["legal_root_move_count"]
    searchmoves = None if mode == "best" else case["root_moves"]
    started = time.monotonic()
    session = None
    try:
        session = UciSession(timeout_seconds, hash_mb)
        measurement = session.search(case["fen"], depth, multipv, searchmoves)
        return {
            "position": case["name"],
            "square": case["square"],
            "legal_root_move_count": case["legal_root_move_count"],
            "mode": mode,
            "repetition": repetition,
            "startup_seconds": round(time.monotonic() - started - measurement["elapsed_seconds"], 4),
            **measurement,
            "error": None,
        }
    except Exception as exc:
        return {
            "position": case["name"],
            "square": case["square"],
            "legal_root_move_count": case["legal_root_move_count"],
            "mode": mode,
            "repetition": repetition,
            "requested_depth": depth,
            "actual_depth": 0,
            "completed": False,
            "timed_out": isinstance(exc, TimeoutError),
            "elapsed_seconds": None,
            "nodes": None,
            "nps": None,
            "engine_time_ms": None,
            "score": None,
            "pv": [],
            "bestmove": None,
            "multipv": multipv,
            "completed_multipv_lines": 0,
            "startup_seconds": round(time.monotonic() - started, 4),
            "error": f"{type(exc).__name__}: {exc}",
        }
    finally:
        if session is not None:
            session.close()


def make_summary(results: list[dict]) -> list[dict]:
    groups: dict[tuple, list[dict]] = {}
    for result in results:
        key = (result["position"], result["mode"], result["requested_depth"])
        groups.setdefault(key, []).append(result)
    summary = []
    for (position, mode, depth), rows in sorted(groups.items()):
        completed_rows = [row for row in rows if row["completed"]]
        elapsed = [row["elapsed_seconds"] for row in completed_rows if row["elapsed_seconds"] is not None]
        nodes = [row["nodes"] for row in completed_rows if row["nodes"] is not None]
        nps = [row["nps"] for row in completed_rows if row["nps"] is not None]
        summary.append({
            "position": position,
            "mode": mode,
            "requested_depth": depth,
            "trials": len(rows),
            "completed_trials": len(completed_rows),
            "median_elapsed_seconds": round(statistics.median(elapsed), 4) if elapsed else None,
            "median_nodes": int(statistics.median(nodes)) if nodes else None,
            "median_nps": int(statistics.median(nps)) if nps else None,
        })
    return summary


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--depths", default="5,6,7,8", help="Comma-separated search depths (default: 5,6,7,8)")
    parser.add_argument("--modes", default="best,multipv", help="Comma-separated modes: best,multipv")
    parser.add_argument("--repetitions", type=int, default=1)
    parser.add_argument("--timeout-seconds", type=float, default=90.0, help="Per-trial search timeout")
    parser.add_argument("--hash-mb", type=int, default=32)
    parser.add_argument("--positions-json", type=Path, help="Optional JSON position corpus")
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/search-depth-benchmark.json")
    args = parser.parse_args()

    try:
        args.depths = [int(item.strip()) for item in args.depths.split(",")]
    except ValueError as exc:
        parser.error(f"Invalid --depths: {exc}")
    if not args.depths or len(set(args.depths)) != len(args.depths) or any(d < 1 or d > 8 for d in args.depths):
        parser.error("--depths must contain unique integers from 1 through 8")
    args.modes = [item.strip() for item in args.modes.split(",")]
    if not args.modes or len(set(args.modes)) != len(args.modes) or any(m not in {"best", "multipv"} for m in args.modes):
        parser.error("--modes must contain unique values from: best,multipv")
    if args.repetitions < 1 or args.repetitions > 20:
        parser.error("--repetitions must be between 1 and 20")
    if args.timeout_seconds <= 0 or args.timeout_seconds > 3600:
        parser.error("--timeout-seconds must be greater than 0 and at most 3600")
    if args.hash_mb < 1 or args.hash_mb > 4096:
        parser.error("--hash-mb must be between 1 and 4096")
    return args


def main() -> int:
    args = parse_args()
    positions = load_positions(args.positions_json)
    results = []
    total = len(positions) * len(args.modes) * len(args.depths) * args.repetitions
    for case in positions:
        for mode in args.modes:
            for depth in args.depths:
                for repetition in range(1, args.repetitions + 1):
                    result = run_trial(
                        case, mode, depth, repetition,
                        args.timeout_seconds, args.hash_mb,
                    )
                    results.append(result)
                    print(
                        f"{result['position']} {mode} d{depth} "
                        f"run {repetition}/{args.repetitions}: "
                        f"actual={result['actual_depth']} "
                        f"nodes={result['nodes']} "
                        f"time={result['elapsed_seconds']}s "
                        f"status={'PASS' if result['completed'] else 'INCOMPLETE'}",
                        flush=True,
                    )

    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT,
            check=True, capture_output=True, text=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = None
    report = {
        "schema_version": 1,
        "created_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "commit": commit,
        "python": sys.version,
        "platform": platform.platform(),
        "cpu": platform.processor() or None,
        "hash_mb": args.hash_mb,
        "threads": 1,
        "positions": [
            {key: case[key] for key in ("name", "fen", "square", "description", "legal_root_move_count")}
            for case in positions
        ],
        "configuration": {
            "depths": args.depths,
            "modes": args.modes,
            "repetitions": args.repetitions,
            "timeout_seconds": args.timeout_seconds,
            "fresh_process_per_trial": True,
            "own_book": False,
        },
        "summary": make_summary(results),
        "results": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    incomplete = [row for row in results if not row["completed"]]
    print(f"Report: {args.output}")
    print(f"Completed trials: {len(results) - len(incomplete)}/{len(results)} of {total}")
    return 0 if not incomplete else 2


if __name__ == "__main__":
    raise SystemExit(main())
