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
import math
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
    "pychess_engine/position.py",
    "pychess_engine/search.py",
    "pychess_engine/see.py",
    "pychess_engine/syzygy.py",
    "pychess_engine/tt.py",
)
ALL_ENGINE_FILES = STRENGTH_FILES + ("pychess_engine/uci.py", "engine.py")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
TIME_CONTROL_RE = re.compile(r"^[0-9]+(?:\.[0-9]+)?\+[0-9]+(?:\.[0-9]+)?$")
_NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+|nan|inf)"
SPRT_RE = re.compile(rf"LLR:\s*(?P<llr>{_NUMBER}).*?\(\s*(?P<lower>{_NUMBER})\s*,\s*(?P<upper>{_NUMBER})\s*\)", re.IGNORECASE | re.MULTILINE)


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
def parse_sprt_summary(stdout: str) -> dict[str, object]:
    match = SPRT_RE.search(stdout)
    if not match:
        return {"decision": "unavailable", "llr": None, "lower_bound": None, "upper_bound": None}
    llr, lower, upper = (float(match.group(k)) for k in ("llr", "lower", "upper"))
    if not all(math.isfinite(v) for v in (llr, lower, upper)) or lower >= upper:
        decision = "inconclusive"
    elif llr <= lower:
        decision = "h0_accepted"
    elif llr >= upper:
        decision = "h1_accepted"
    else:
        decision = "inconclusive"
    return {"decision": decision, "llr": llr, "lower_bound": lower, "upper_bound": upper}


def summarize_strength_status(experiments: dict[str, object], measurement_valid: bool) -> str:
    """Never expose an SPRT strength decision when the underlying match data is invalid."""
    if not measurement_valid:
        return "not_evaluable_invalid_measurement"
    report["strength_status"] = summarize_strength_status(experiments, all_valid)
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
        "measurement_status": report["measurement_status"],
        "strength_status": report["strength_status"],
        "experiments": report["experiments"],
        "report": str(report_path),
    }, ensure_ascii=False, indent=2))
    return 2 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
