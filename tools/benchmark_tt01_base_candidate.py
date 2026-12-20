#!/usr/bin/env python3
"""Direct, paired TT-01 A/B benchmark for two pinned PyChess source revisions.

Each measurement starts a fresh UCI process and therefore a fresh TT. Pair
order alternates A->B, B->A by repetition. Search time excludes process startup
and TT allocation; startup and allocation evidence are recorded separately.
"""
from __future__ import annotations

import argparse
from array import array
import datetime as dt
import json
import os
import platform
import queue
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

BASE_SHA = "95bb9f9b410936c8c9e6b946f543bb3a00e92faf"
CANDIDATE_SHA = "7b7243f0a6949306ee4e0ece2c7350bbe050ecbb"
HASH_MB = 32
THREADS = 1
MULTIPV = 1
OWN_BOOK = False

POSITIONS = {
    "starting": {
        "name": "Starting Position",
        "fen": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
    },
    "kiwipete": {
        "name": "Kiwipete",
        "fen": "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
    },
}


def command_output(command: list[str], cwd: Path) -> str:
    result = subprocess.run(
        command, cwd=cwd, check=True, capture_output=True, text=True
    )
    return result.stdout.strip()


def source_revision(source_dir: Path) -> dict:
    head = command_output(["git", "rev-parse", "HEAD"], source_dir)
    tree = command_output(["git", "rev-parse", "HEAD^{tree}"], source_dir)
    status = command_output(["git", "status", "--porcelain"], source_dir)
    return {"head": head, "tree": tree, "working_tree_clean": not bool(status), "status": status}


def cpu_model() -> str | None:
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.lower().startswith(("model name", "hardware")) and ":" in line:
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or None


def runtime_environment() -> dict:
    return {
        "python_version": platform.python_version(),
        "python_full_version": sys.version,
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor() or None,
        "cpu_model": cpu_model(),
        "cpu_count": os.cpu_count(),
        "runner_name": os.environ.get("RUNNER_NAME"),
        "runner_os": os.environ.get("RUNNER_OS"),
        "image_os": os.environ.get("ImageOS"),
        "image_version": os.environ.get("ImageVersion"),
        "github_run_id": os.environ.get("GITHUB_RUN_ID"),
        "github_run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
        "github_workflow": os.environ.get("GITHUB_WORKFLOW"),
        "github_ref": os.environ.get("GITHUB_REF"),
    }


def parse_info_line(line: str) -> dict | None:
    tokens = line.split()
    if not tokens or tokens[0] != "info" or "depth" not in tokens or "score" not in tokens:
        return None
    try:
        depth = int(tokens[tokens.index("depth") + 1])
        score_index = tokens.index("score")
        score_kind = tokens[score_index + 1]
        score_value = int(tokens[score_index + 2])
        if depth < 1 or score_kind not in {"cp", "mate"}:
            return None

        def integer_field(name: str) -> int | None:
            if name not in tokens:
                return None
            value = int(tokens[tokens.index(name) + 1])
            return value if value >= 0 else None

        pv_index = tokens.index("pv") if "pv" in tokens else len(tokens)
        return {
            "depth": depth,
            "score": {"kind": score_kind, "value": score_value},
            "nodes": integer_field("nodes"),
            "nps": integer_field("nps"),
            "engine_time_ms": integer_field("time"),
            "pv": tokens[pv_index + 1:] if pv_index < len(tokens) else [],
        }
    except (ValueError, IndexError):
        return None


class UciSession:
    """One fresh engine process, configured and verified before one search."""

    REQUIRED_OPTIONS = {"hash", "threads", "multipv", "ownbook"}

    def __init__(self, source_dir: Path, timeout_seconds: float, hash_mb: int):
        self.source_dir = source_dir
        self.timeout_seconds = timeout_seconds
        self.lines: queue.Queue[str | None] = queue.Queue()
        self.options: dict[str, str] = {}
        self.process = subprocess.Popen(
            [sys.executable, "-u", str(source_dir / "engine.py")],
            cwd=str(source_dir),
            env={**os.environ, "PYTHONHASHSEED": "0"},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        self.reader = threading.Thread(target=self._read_stdout, daemon=True)
        self.reader.start()
        self.started_at = time.perf_counter()
        try:
            self._send("uci")
            deadline = time.monotonic() + min(timeout_seconds, 30.0)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Timed out waiting for UCI uciok")
                line = self._next_line(remaining)
                if line.startswith("option name "):
                    match = re.match(r"^option name (.+?) type ", line, re.IGNORECASE)
                    if match:
                        self.options[match.group(1).strip().lower()] = line
                if line == "uciok":
                    break

            missing = sorted(self.REQUIRED_OPTIONS - set(self.options))
            if missing:
                raise RuntimeError(f"Engine did not advertise required UCI options: {missing}")

            thread_option = self.options["threads"].lower()
            if not re.search(r"\bmin 1 max 1\b", thread_option):
                raise RuntimeError(f"Threads option is not constrained to one thread: {thread_option}")

            self._send(f"setoption name Hash value {hash_mb}")
            self._send(f"setoption name Threads value {THREADS}")
            self._send(f"setoption name MultiPV value {MULTIPV}")
            self._send(f"setoption name OwnBook value {'true' if OWN_BOOK else 'false'}")
            self._send("isready")
            self._wait_for_exact("readyok", min(timeout_seconds, 30.0))
            self.ready_at = time.perf_counter()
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

    def search(self, fen: str, depth: int) -> dict:
        self._send("position fen " + fen)
        started = time.perf_counter()
        self._send(f"go depth {depth}")
        deadline = time.monotonic() + self.timeout_seconds
        timed_out = False
        stop_deadline = None
        bestmove = None
        target_info = None
        highest_info_depth = 0
        last_info_line = None

        while bestmove is None:
            now = time.monotonic()
            if not timed_out and now >= deadline:
                timed_out = True
                stop_deadline = now + 10.0
                self._send("stop")
            if timed_out and stop_deadline is not None and now >= stop_deadline:
                raise TimeoutError("Engine did not return bestmove after stop")
            wait_until = stop_deadline if timed_out else deadline
            try:
                line = self._next_line(min(0.5, max(0.01, wait_until - now)))
            except TimeoutError:
                continue

            if line.startswith("info "):
                last_info_line = line
                parsed = parse_info_line(line)
                if parsed is not None:
                    highest_info_depth = max(highest_info_depth, parsed["depth"])
                    if parsed["depth"] == depth:
                        target_info = parsed
            elif line.startswith("bestmove "):
                parts = line.split()
                bestmove = parts[1] if len(parts) > 1 else None

        elapsed = time.perf_counter() - started
        info = target_info or {}
        completed = (
            not timed_out
            and bestmove not in (None, "(none)")
            and target_info is not None
            and bool(info.get("pv"))
            and info.get("nodes") is not None
            and info.get("nps") is not None
        )
        return {
            "requested_depth": depth,
            "actual_depth": highest_info_depth,
            "completed": completed,
            "timed_out": timed_out,
            "bestmove": bestmove,
            "score": info.get("score"),
            "pv": info.get("pv", []),
            "nodes": info.get("nodes"),
            "nps": info.get("nps"),
            "engine_time_ms": info.get("engine_time_ms"),
            "elapsed_seconds": round(elapsed, 6),
            "last_info_line": last_info_line,
        }

    def close(self) -> str:
        if self.process.poll() is None:
            try:
                self._send("quit")
            except (OSError, RuntimeError):
                pass
            try:
                self.process.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                try:
                    self.process.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=2.0)

        self.reader.join(timeout=2.0)
        if self.process.stdout is not None:
            try:
                self.process.stdout.close()
            except (OSError, ValueError):
                pass
        stderr = ""
        if self.process.stderr is not None:
            try:
                stderr = self.process.stderr.read()
                self.process.stderr.close()
            except (OSError, ValueError):
                pass
        if self.process.stdin is not None:
            try:
                self.process.stdin.close()
            except (OSError, ValueError):
                pass
        return stderr


def verify_source_contract(source_dir: Path) -> list[str]:
    errors = []
    uci_path = source_dir / "pychess_engine" / "uci.py"
    engine_path = source_dir / "engine.py"
    if not engine_path.is_file():
        errors.append(f"missing engine entrypoint: {engine_path}")
    if not uci_path.is_file():
        errors.append(f"missing UCI implementation: {uci_path}")
        return errors
    text = uci_path.read_text(encoding="utf-8")
    required_fragments = (
        'elif name == "ownbook":',
        'engine.own_book = value.lower() in ("true", "1")',
        'elif name == "multipv":',
        "engine.multipv = max(1, min(int(value), 64))",
        'elif name == "threads":',
        "engine.threads = 1",
        'if name == "hash":',
        "engine.tt.resize(mb)",
    )
    for fragment in required_fragments:
        if fragment not in text:
            errors.append(f"UCI setting implementation missing: {fragment}")
    return errors


def verify_hash_allocation(stderr: str, hash_mb: int) -> bool:
    entry_bytes = (
        array("Q").itemsize
        + 2 * array("i").itemsize
        + array("h").itemsize
        + array("b").itemsize
    )
    entries = 1024
    while (entries * 2) * entry_bytes <= hash_mb * 1024 * 1024:
        entries *= 2
    expected_mib = (entries * entry_bytes) / (1024.0 * 1024.0)
    pattern = rf"Hash={hash_mb}MB requested -> {expected_mib:.1f}MB allocated"
    return re.search(pattern, stderr) is not None and "MemoryError" not in stderr


def run_trial(
    source_label: str,
    source_dir: Path,
    expected_sha: str,
    actual_sha: str,
    position_key: str,
    depth: int,
    repetition: int,
    pair_order: str,
    timeout_seconds: float,
) -> dict:
    case = POSITIONS[position_key]
    session = None
    startup_seconds = None
    stderr = ""
    error = None
    measurement = {
        "requested_depth": depth,
        "actual_depth": 0,
        "completed": False,
        "timed_out": False,
        "bestmove": None,
        "score": None,
        "pv": [],
        "nodes": None,
        "nps": None,
        "engine_time_ms": None,
        "elapsed_seconds": None,
        "last_info_line": None,
    }
    try:
        session = UciSession(source_dir, timeout_seconds, HASH_MB)
        startup_seconds = round(session.ready_at - session.started_at, 6)
        measurement = session.search(case["fen"], depth)
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    finally:
        if session is not None:
            stderr = session.close()

    hash_verified = verify_hash_allocation(stderr, HASH_MB)
    settings_verified = session is not None and hash_verified
    if session is not None:
        settings_verified = settings_verified and session.REQUIRED_OPTIONS.issubset(session.options)
    valid = bool(measurement["completed"] and settings_verified and error is None)
    return {
        "record_type": "trial",
        "source": source_label,
        "expected_sha": expected_sha,
        "actual_sha": actual_sha,
        "position": position_key,
        "fen": case["fen"],
        "depth": depth,
        "repetition": repetition,
        "pair_order": pair_order,
        "timeout_seconds": timeout_seconds,
        "hash_mb": HASH_MB,
        "threads": THREADS,
        "multipv": MULTIPV,
        "own_book": OWN_BOOK,
        "fresh_process_and_tt": True,
        "startup_seconds": startup_seconds,
        "settings_verified": settings_verified,
        "hash_allocation_verified": hash_verified,
        "trial_valid": valid,
        "trial_status": "complete" if valid else "incomplete",
        "error": error,
        "stderr": stderr.strip(),
        **measurement,
    }


def append_jsonl(path: Path, value: dict):
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-dir", type=Path, required=True)
    parser.add_argument("--candidate-dir", type=Path, required=True)
    parser.add_argument("--position", choices=sorted(POSITIONS), required=True)
    parser.add_argument("--depth", type=int, choices=(5, 6, 7, 8), required=True)
    parser.add_argument("--python-version", choices=("3.11", "3.12"), required=True)
    parser.add_argument("--repetition-start", type=int, choices=range(1, 11), required=True)
    parser.add_argument("--repetitions", type=int, choices=range(1, 11), required=True)
    parser.add_argument("--timeout-seconds", type=float, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.repetition_start + args.repetitions - 1 > 10:
        parser.error("repetition range must not exceed 10")
    if args.timeout_seconds <= 0 or args.timeout_seconds > 3600:
        parser.error("--timeout-seconds must be >0 and <=3600")
    return args


def main() -> int:
    args = parse_args()
    args.base_dir = args.base_dir.resolve()
    args.candidate_dir = args.candidate_dir.resolve()
    args.output.parent.mkdir(parents=True, exist_ok=True)

    environment = runtime_environment()
    preflight_errors = []
    if ".".join(platform.python_version_tuple()[:2]) != args.python_version:
        preflight_errors.append(
            f"Python runtime mismatch: expected {args.python_version}, "
            f"got {platform.python_version()}"
        )

    source_map = {
        "A": (args.base_dir, BASE_SHA),
        "B": (args.candidate_dir, CANDIDATE_SHA),
    }
    revisions = {}
    for label, (source_dir, expected_sha) in source_map.items():
        try:
            revision = source_revision(source_dir)
            revisions[label] = revision
            if revision["head"] != expected_sha:
                preflight_errors.append(
                    f"{label} SHA mismatch: expected {expected_sha}, got {revision['head']}"
                )
            if not revision["working_tree_clean"]:
                preflight_errors.append(f"{label} checkout is not clean: {revision['status']}")
            preflight_errors.extend(
                f"{label}: {item}" for item in verify_source_contract(source_dir)
            )
        except Exception as exc:
            preflight_errors.append(f"{label} source verification failed: {type(exc).__name__}: {exc}")

    header = {
        "record_type": "environment",
        "created_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "python_matrix_version": args.python_version,
        "runtime": environment,
        "sources": revisions,
        "expected_sources": {"A": BASE_SHA, "B": CANDIDATE_SHA},
        "configuration": {
            "hash_mb": HASH_MB,
            "threads": THREADS,
            "multipv": MULTIPV,
            "own_book": OWN_BOOK,
            "fresh_process_and_tt_per_trial": True,
            "positions": POSITIONS,
            "depth": args.depth,
            "repetition_start": args.repetition_start,
            "repetitions": args.repetitions,
            "timeout_seconds": args.timeout_seconds,
            "pair_order": "odd repetition A->B; even repetition B->A",
            "elapsed_seconds_scope": "UCI go depth to bestmove; excludes process startup and TT allocation",
        },
        "workflow": {
            "run_id": os.environ.get("GITHUB_RUN_ID"),
            "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
            "job": os.environ.get("GITHUB_JOB"),
        },
        "preflight_errors": preflight_errors,
    }
    args.output.write_text("", encoding="utf-8")
    append_jsonl(args.output, header)

    if preflight_errors:
        for error in preflight_errors:
            print(f"PRE-FLIGHT ERROR: {error}", file=sys.stderr)
        return 2

    total = args.repetitions * 2
    completed = 0
    for repetition in range(args.repetition_start, args.repetition_start + args.repetitions):
        order = ("A", "B") if repetition % 2 == 1 else ("B", "A")
        pair_order = "A->B" if order == ("A", "B") else "B->A"
        for label in order:
            source_dir, expected_sha = source_map[label]
            row = run_trial(
                label,
                source_dir,
                expected_sha,
                revisions[label]["head"],
                args.position,
                args.depth,
                repetition,
                pair_order,
                args.timeout_seconds,
            )
            row["runtime_python"] = args.python_version
            row["runtime_python_full"] = platform.python_version()
            row["runtime_platform"] = environment["platform"]
            append_jsonl(args.output, row)
            if row["trial_valid"]:
                completed += 1
            print(
                f"{args.python_version} {args.position} d{args.depth} "
                f"rep {repetition}/10 {label}: "
                f"depth={row['actual_depth']} nodes={row['nodes']} "
                f"time={row['elapsed_seconds']}s "
                f"status={row['trial_status']}",
                flush=True,
            )

    print(f"Valid measurements: {completed}/{total}; raw={args.output}")
    return 0 if completed == total else 2


if __name__ == "__main__":
    raise SystemExit(main())
