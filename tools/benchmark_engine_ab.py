#!/usr/bin/env python3
"""Paired-strength A/B tournaments for two exact PyChess Git commits.

Runs two independent Fastchess SPRT experiments: equal node budgets and equal
wall-clock time controls. Each opening is played twice with colors swapped.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import random
import chess
import os
import platform
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pychess_engine.position import Position


# Twenty fixed, independently named legal opening lines. They are converted to
# EPD at runtime by the candidate revision's own Position implementation.
OPENINGS = (
    ("ruy-lopez", ("e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6", "b5a4", "g8f6", "e1g1", "f8e7")),
    ("italian", ("e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "f8c5", "c2c3", "g8f6", "d2d4", "e5d4")),
    ("sicilian", ("e2e4", "c7c5", "g1f3", "d7d6", "d2d4", "c5d4", "f3d4", "g8f6", "b1c3", "a7a6")),
    ("caro-kann", ("e2e4", "c7c6", "d2d4", "d7d5", "b1c3", "d5e4", "c3e4", "c8f5", "e4g3", "f5g6")),
    ("french", ("e2e4", "e7e6", "d2d4", "d7d5", "b1c3", "g8f6", "e4e5", "f6d7", "f2f4", "c7c5")),
    ("queens-gambit", ("d2d4", "d7d5", "c2c4", "e7e6", "b1c3", "g8f6", "c1g5", "f8e7", "e2e3", "e8g8")),
    ("kings-indian", ("d2d4", "g8f6", "c2c4", "g7g6", "b1c3", "f8g7", "e2e4", "d7d6", "g1f3", "e8g8")),
    ("english", ("c2c4", "e7e5", "b1c3", "g8f6", "g1f3", "b8c6", "g2g3", "d7d5", "c4d5", "f6d5")),
    ("nimzo-indian", ("d2d4", "g8f6", "c2c4", "e7e6", "b1c3", "f8b4", "e2e3", "e8g8", "f1d3", "d7d5")),
    ("scotch", ("e2e4", "e7e5", "g1f3", "b8c6", "d2d4", "e5d4", "f3d4", "g8f6", "b1c3", "f8b4")),
    ("slav", ("d2d4", "d7d5", "c2c4", "c7c6", "g1f3", "g8f6", "b1c3", "d5c4", "a2a4", "c8f5")),
    ("london", ("d2d4", "d7d5", "c1f4", "g8f6", "e2e3", "e7e6", "g1f3", "c7c5", "c2c3", "b8c6")),
    ("pirc", ("e2e4", "d7d6", "d2d4", "g8f6", "b1c3", "g7g6", "c1e3", "f8g7", "d1d2", "e8g8")),
    ("vienna", ("e2e4", "e7e5", "b1c3", "b8c6", "f2f4", "e5f4", "g1f3", "g7g5", "d2d4", "d7d5")),
    ("danish-gambit", ("e2e4", "e7e5", "d2d4", "e5d4", "c2c3", "d4c3", "b1c3", "f8b4", "f1c4", "g8f6")),
    ("queens-indian", ("d2d4", "g8f6", "c2c4", "e7e6", "g1f3", "b7b6", "g2g3", "c8b7", "f1g2", "f8e7")),
    ("dutch", ("d2d4", "f7f5", "c2c4", "g8f6", "b1c3", "e7e6", "g1f3", "f8b4", "c1d2", "e8g8")),
    ("scandinavian", ("e2e4", "d7d5", "e4d5", "d8d5", "b1c3", "d5a5", "d2d4", "g8f6", "g1f3", "c8g4")),
    ("four-knights", ("e2e4", "e7e5", "g1f3", "b8c6", "b1c3", "g8f6", "f1b5", "f8b4", "e1g1", "e8g8")),
    ("petrov", ("e2e4", "e7e5", "g1f3", "g8f6", "f3e5", "d7d6", "e5f3", "f6e4", "d2d4", "d6d5")),
)

DEFAULT_BASELINE_SHA = "42e99cab2a90f3207ee4165577f9624491db5a9a"
DEFAULT_OPENING_SEED = 20261214
OPENING_VARIANTS_PER_FAMILY = 16

STRENGTH_FILES = (
    "pychess_engine/book.py",
    "pychess_engine/constants.py",
    "pychess_engine/eval.py",
    "pychess_engine/position.py",
    "pychess_engine/search.py",
    "pychess_engine/see.py",
    "pychess_engine/syzygy.py",
    "pychess_engine/tt.py",
)
DECISION_FILES = (
    "pychess_engine/book.py",
    "pychess_engine/constants.py",
    "pychess_engine/eval.py",
    "pychess_engine/search.py",
    "pychess_engine/see.py",
    "pychess_engine/syzygy.py",
    "pychess_engine/tt.py",
)
ALL_ENGINE_FILES = STRENGTH_FILES + ("pychess_engine/uci.py", "engine.py")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
TIME_CONTROL_RE = re.compile(r"^[0-9]+(?:\.[0-9]+)?\+[0-9]+(?:\.[0-9]+)?$")


def _run_git(*args: str, cwd: Path = ROOT) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def validate_sha(value: str) -> str:
    if not SHA_RE.fullmatch(value):
        raise ValueError(f"Expected a full 40-character lowercase commit SHA, got {value!r}")
    return value


def resolve_commit(value: str) -> str:
    validate_sha(value)
    resolved = _run_git("rev-parse", "--verify", f"{value}^{{commit}}")
    if resolved != value:
        raise ValueError(f"Commit resolution changed the supplied SHA: {value} -> {resolved}")
    return resolved


def build_opening_epd(seed: int = DEFAULT_OPENING_SEED) -> tuple[list[str], list[dict[str, object]]]:
    """Build a deterministic 320-position EPD suite checked by python-chess and PyChess."""
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0 or seed > 2**63 - 1:
        raise ValueError("opening seed must be an integer in [0, 2**63-1]")
    epd_lines: list[str] = []
    metadata: list[dict[str, object]] = []
    seen: set[str] = set()
    for family_name, moves in OPENINGS:
        base = chess.Board()
        for ply, token in enumerate(moves, start=1):
            try:
                move = chess.Move.from_uci(token)
            except ValueError as exc:
                raise ValueError(f"Opening {family_name!r} has malformed UCI move {token!r} at ply {ply}") from exc
            if move not in base.legal_moves:
                raise ValueError(f"Opening {family_name!r} contains illegal move {token!r} at ply {ply}")
            base.push(move)
        if not base.is_valid() or base.is_game_over(claim_draw=True):
            raise ValueError(f"Opening family {family_name!r} reaches an invalid or terminal position")
        for variant in range(OPENING_VARIANTS_PER_FAMILY):
            accepted = False
            for retry in range(100):
                board = base.copy(stack=False)
                material = f"{seed}:{family_name}:{variant}:{retry}".encode("utf-8")
                local_seed = int.from_bytes(hashlib.sha256(material).digest()[:8], "big")
                rng = random.Random(local_seed)
                extra_plies = 0 if variant == 0 else 2 + (variant % 5) + (retry % 3)
                extra_moves: list[str] = []
                for _ in range(extra_plies):
                    legal_continuations = []
                    for candidate_move in list(board.legal_moves):
                        probe = board.copy(stack=False)
                        probe.push(candidate_move)
                        if not probe.is_game_over(claim_draw=True):
                            legal_continuations.append(candidate_move)
                    if not legal_continuations:
                        break
                    selected = rng.choice(legal_continuations)
                    extra_moves.append(selected.uci())
                    board.push(selected)
                if not board.is_valid() or board.is_game_over(claim_draw=True):
                    continue
                fen = board.fen(en_passant="fen")
                fields = fen.split()
                if len(fields) != 6:
                    raise ValueError(f"Malformed six-field FEN in opening {family_name!r}")
                epd = " ".join(fields[:4])
                if epd in seen:
                    continue
                engine_position = Position(fen, strict_fen=True)
                if engine_position.to_fen() != fen:
                    raise ValueError(f"PyChess FEN round-trip changed {family_name!r}")
                seen.add(epd)
                epd_lines.append(epd)
                metadata.append({
                    "name": f"{family_name}-v{variant:02d}",
                    "opening_family": family_name,
                    "opening_moves_uci": list(moves),
                    "variant_moves_uci": extra_moves,
                    "fen": fen,
                    "epd": epd,
                })
                accepted = True
                break
            if not accepted:
                raise ValueError(f"Could not generate unique {family_name!r} variant {variant}")
    expected = len(OPENINGS) * OPENING_VARIANTS_PER_FAMILY
    if len(epd_lines) != expected or len(set(epd_lines)) != expected:
        raise ValueError(f"Expected exactly {expected} unique legal openings")
    return epd_lines, metadata

def _hash_files(root: Path, relative_paths: tuple[str, ...]) -> str:
    digest = hashlib.sha256()
    for relative in relative_paths:
        path = root / relative
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        if path.is_file():
            digest.update(path.read_bytes())
        else:
            digest.update(b"<missing>")
        digest.update(b"\0")
    return digest.hexdigest()


def _changed_files(baseline_sha: str, candidate_sha: str) -> list[str]:
    output = _run_git("diff", "--name-only", baseline_sha, candidate_sha)
    return [line for line in output.splitlines() if line]


def build_fastchess_command(
    fastchess: Path, python_executable: str, baseline_dir: Path, candidate_dir: Path,
    opening_file: Path, output_dir: Path, *, mode: str, rounds: int, nodes_per_move: int,
    time_control: str, hash_mb: int, elo0: float, elo1: float, alpha: float, beta: float,
    opening_seed: int = 20261214,
) -> list[str]:
    if mode not in ("fixed_nodes", "fixed_time"):
        raise ValueError(f"Unsupported experiment mode: {mode}")
    # Candidate first: Fastchess H1 must represent the proposed candidate.
    command = [str(fastchess), "-engine", f"cmd={python_executable}", 'args="engine.py"',
               f"dir={candidate_dir}", "name=PyChess-candidate"]
    if mode == "fixed_nodes": command.append(f"nodes={nodes_per_move}")
    command.extend(["-engine", f"cmd={python_executable}", 'args="engine.py"',
                    f"dir={baseline_dir}", "name=PyChess-baseline"])
    if mode == "fixed_nodes": command.append(f"nodes={nodes_per_move}")
    shared = [f"option.Hash={hash_mb}", "option.OwnBook=false", "option.Threads=1"]
    if mode == "fixed_time": shared.insert(0, f"tc={time_control}")
    label = "nodes" if mode == "fixed_nodes" else "time"
    command.extend(["-each", *shared, "-openings", f"file={opening_file}", "format=epd",
        "order=random", "-srand", str(opening_seed), "-rounds", str(rounds), "-repeat",
        "-concurrency", "1", "-maxmoves", "200", "-sprt", f"elo0={elo0}", f"elo1={elo1}",
        f"alpha={alpha}", f"beta={beta}", "model=logistic", "-strict",
        "-event", f"PyChess_AB_{label}", "-pgnout", f"file={output_dir / 'games.pgn'}",
        "notation=uci", "nodes=true", "nps=true", "pv=true", "timeleft=true", "append=false",
        "-events", f"file={output_dir / 'events.ndjson'}", "info=true", "interval=250",
        "-log", f"file={output_dir / 'fastchess.log'}", "level=info", "append=false"])
    return command
def run_experiment(
    command: list[str],
    output_dir: Path,
    timeout_seconds: int,
) -> dict[str, object]:
    output_dir.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    try:
        result = subprocess.run(
            command,
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            env={
                **os.environ,
                "PYTHONUNBUFFERED": "1",
                "PYTHONDONTWRITEBYTECODE": "1",
            },
            check=False,
        )
        (output_dir / "stdout.txt").write_text(result.stdout, encoding="utf-8")
        (output_dir / "stderr.txt").write_text(result.stderr, encoding="utf-8")
        return {
            "returncode": result.returncode,
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "stdout_file": "stdout.txt",
            "stderr_file": "stderr.txt",
            "pgn_file": "games.pgn" if (output_dir / "games.pgn").exists() else None,
            "events_file": "events.ndjson" if (output_dir / "events.ndjson").exists() else None,
            "log_file": "fastchess.log" if (output_dir / "fastchess.log").exists() else None,
        }
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        (output_dir / "stdout.txt").write_text(stdout, encoding="utf-8")
        (output_dir / "stderr.txt").write_text(stderr, encoding="utf-8")
        return {
            "returncode": None,
            "timed_out": True,
            "timeout_seconds": timeout_seconds,
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "stdout_file": "stdout.txt",
            "stderr_file": "stderr.txt",
            "pgn_file": "games.pgn" if (output_dir / "games.pgn").exists() else None,
            "events_file": "events.ndjson" if (output_dir / "events.ndjson").exists() else None,
            "log_file": "fastchess.log" if (output_dir / "fastchess.log").exists() else None,
        }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-sha", default="42e99cab2a90f3207ee4165577f9624491db5a9a", help="Full baseline SHA (defaults to PR #23 head)")
    parser.add_argument("--candidate-sha", required=True, help="Full SHA of the checked-out candidate commit")
    parser.add_argument("--fastchess", required=True, type=Path, help="Path to the pinned Fastchess binary")
    parser.add_argument("--rounds", type=int, default=100, help="Maximum paired opening rounds")
    parser.add_argument("--nodes-per-move", type=int, default=100_000)
    parser.add_argument("--time-control", default="10+0.1", help="Fastchess time control, e.g. 10+0.1")
    parser.add_argument("--hash-mb", type=int, default=32)
    parser.add_argument("--opening-seed", type=int, default=20261214)
    parser.add_argument("--elo0", type=float, default=0.0)
    parser.add_argument("--elo1", type=float, default=2.0)
    parser.add_argument("--alpha", type=float, default=0.05)
    parser.add_argument("--beta", type=float, default=0.05)
    parser.add_argument("--timeout-minutes", type=int, default=150)
    parser.add_argument("--output-dir", type=Path, default=Path("artifacts/engine-ab"))
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        baseline_sha = resolve_commit(args.baseline_sha)
        candidate_sha = resolve_commit(args.candidate_sha)
        if baseline_sha == candidate_sha:
            raise ValueError("Baseline and candidate commits must be different")
        checked_out_sha = _run_git("rev-parse", "HEAD")
        if checked_out_sha != candidate_sha:
            raise ValueError(
                f"Candidate SHA must equal checked-out HEAD: HEAD={checked_out_sha}, "
                f"candidate={candidate_sha}"
            )
        if _run_git("status", "--porcelain", "--untracked-files=no"):
            raise ValueError("Tracked working-tree changes are present; use a clean candidate checkout")
        if args.rounds < 2 or args.rounds > len(OPENINGS) * OPENING_VARIANTS_PER_FAMILY:
            raise ValueError(f"--rounds must be in [2, {len(OPENINGS) * OPENING_VARIANTS_PER_FAMILY}]")
        if args.nodes_per_move < 1_000:
            raise ValueError("--nodes-per-move must be at least 1000")
        if args.hash_mb < 1 or args.hash_mb > 4096:
            raise ValueError("--hash-mb must be in [1, 4096]")
        if not TIME_CONTROL_RE.fullmatch(args.time_control):
            raise ValueError("--time-control must use Fastchess M+S syntax, e.g. 10+0.1")
        if args.elo0 >= args.elo1:
            raise ValueError("--elo0 must be lower than --elo1")
        if not (0 < args.alpha < 1 and 0 < args.beta < 1):
            raise ValueError("--alpha and --beta must be strictly between 0 and 1")
        if args.timeout_minutes < 1 or args.timeout_minutes > 150:
            raise ValueError("--timeout-minutes must be in [1, 150]")
        if args.opening_seed < 0 or args.opening_seed > 2**63 - 1:
            raise ValueError("--opening-seed must be in [0, 2**63-1]")
        fastchess = args.fastchess.resolve()
        if not fastchess.is_file():
            raise FileNotFoundError(f"Fastchess binary not found: {fastchess}")
        version_result = subprocess.run(
            [str(fastchess), "-version"], capture_output=True, text=True, check=True
        )
        version = (version_result.stdout + version_result.stderr).strip()
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        print(f"Engine A/B preflight failed: {exc}", file=sys.stderr)
        return 2

    changed_files = _changed_files(baseline_sha, candidate_sha)
    relevant_changed = sorted(set(changed_files).intersection(STRENGTH_FILES))
    decision_changed = sorted(set(changed_files).intersection(DECISION_FILES))
    runtime_changed = sorted(set(changed_files).intersection({"pychess_engine/uci.py", "engine.py"}))
    epd_lines, opening_metadata = build_opening_epd(args.opening_seed)
    opening_payload = ("\n".join(epd_lines) + "\n").encode("utf-8")
    opening_sha256 = hashlib.sha256(opening_payload).hexdigest()

    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "openings.epd").write_bytes(opening_payload)

    report: dict[str, object] = {
        "schema_version": 1,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "repository": _run_git("remote", "get-url", "origin"),
        "baseline_sha": baseline_sha,
        "candidate_sha": candidate_sha,
        "checked_out_sha": checked_out_sha,
        "changed_files": changed_files,
        "strength_related_files_changed": relevant_changed,
        "decision_logic_files_changed": decision_changed,
        "engine_runtime_files_changed": runtime_changed,
        "strength_source_sha256": {
            "baseline": None,
            "candidate": _hash_files(ROOT, STRENGTH_FILES),
        },
        "decision_logic_sha256": {
            "baseline": None,
            "candidate": _hash_files(ROOT, DECISION_FILES),
        },
        "all_engine_source_sha256": {
            "baseline": None,
            "candidate": _hash_files(ROOT, ALL_ENGINE_FILES),
        },
        "fastchess_version": version,
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "machine": platform.machine(),
            "processor": platform.processor(),
            "cpu_count": os.cpu_count(),
        },
        "protocol": {
            "opening_count": len(opening_metadata),
            "opening_set_sha256": opening_sha256,
            "rounds_per_experiment": args.rounds,
            "games_per_round": 2,
            "color_swap": "Fastchess default paired repeat; -noswap is not set",
            "concurrency": 1,
            "hash_mb": args.hash_mb,
            "threads": 1,
            "own_book": False,
            "max_moves": 200,
            "sprt": {
                "model": "logistic",
                "elo0": args.elo0,
                "elo1": args.elo1,
                "alpha": args.alpha,
                "beta": args.beta,
            },
            "fixed_nodes_per_move": args.nodes_per_move,
            "fixed_time_control": args.time_control,
        },
        "openings": opening_metadata,
        "experiments": {},
        "interpretation": (
            "The SPRT output compares these exact commits under the stated resource "
            "budget. An unfinished test is inconclusive, not a pass. NPS is a "
            "performance metric, not a playing-strength conclusion."
        ),
        "workflow": {
            "run_id": os.environ.get("GITHUB_RUN_ID"),
            "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
            "event": os.environ.get("GITHUB_EVENT_NAME"),
        },
    }

    baseline_worktree: Path | None = None
    failed = False
    try:
        with tempfile.TemporaryDirectory(prefix="pychess-engine-ab-") as temporary:
            baseline_worktree = Path(temporary) / "baseline"
            _run_git("worktree", "add", "--detach", str(baseline_worktree), baseline_sha)
            if not (baseline_worktree / "engine.py").is_file() or not (ROOT / "engine.py").is_file():
                raise FileNotFoundError("Both commits must contain engine.py")

            report["strength_source_sha256"]["baseline"] = _hash_files(baseline_worktree, STRENGTH_FILES)
            report["decision_logic_sha256"]["baseline"] = _hash_files(baseline_worktree, DECISION_FILES)
            report["all_engine_source_sha256"]["baseline"] = _hash_files(baseline_worktree, ALL_ENGINE_FILES)

            for mode in ("fixed_nodes", "fixed_time"):
                experiment_dir = output_dir / mode
                command = build_fastchess_command(
                    fastchess,
                    sys.executable,
                    baseline_worktree,
                    ROOT,
                    output_dir / "openings.epd",
                    experiment_dir,
                    mode=mode,
                    rounds=args.rounds,
                    nodes_per_move=args.nodes_per_move,
                    time_control=args.time_control,
                    hash_mb=args.hash_mb,
                    elo0=args.elo0,
                    elo1=args.elo1,
                    alpha=args.alpha,
                    beta=args.beta,
                    opening_seed=args.opening_seed,
                )
                result = run_experiment(command, experiment_dir, args.timeout_minutes * 60)
                result["command"] = command
                result["strength_source_changed"] = (
                    report["strength_source_sha256"]["baseline"]
                    != report["strength_source_sha256"]["candidate"]
                )
                result["decision_logic_changed"] = (
                    report["decision_logic_sha256"]["baseline"]
                    != report["decision_logic_sha256"]["candidate"]
                )
                report["experiments"][mode] = result
                if result.get("returncode") != 0:
                    failed = True
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        report["execution_error"] = str(exc)
        failed = True
    finally:
        if baseline_worktree is not None and baseline_worktree.exists():
            try:
                _run_git("worktree", "remove", str(baseline_worktree))
            except (OSError, subprocess.CalledProcessError):
                failed = True
                report["cleanup_warning"] = "Baseline worktree could not be cleanly removed"

    report_path = output_dir / "engine-ab-report.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "baseline_sha": baseline_sha,
        "candidate_sha": candidate_sha,
        "strength_related_files_changed": relevant_changed,
        "decision_logic_files_changed": decision_changed,
        "fastchess_version": version,
        "experiments": report["experiments"],
        "report": str(report_path),
    }, ensure_ascii=False, indent=2))
    return 2 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
