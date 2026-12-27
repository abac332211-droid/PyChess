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
import signal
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
from tools.search61_fastchess_gate import launch_fastchess
from tools.search61_position_identity import canonical_epd_identity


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

MAX_MOVES = 200
MIN_H0_STRENGTH_ROUNDS = 511  # Pentanomial H0 reachability floor for the pinned default hypotheses
MIN_STRENGTH_ROUNDS = 513  # Pentanomial H1 reachability floor for the pinned default hypotheses
SPRT_REGULARIZATION = 1e-3
DEFAULT_BASELINE_SHA = "42e99cab2a90f3207ee4165577f9624491db5a9a"
DEFAULT_OPENING_SEED = 20261214
OPENING_VARIANTS_PER_FAMILY = 32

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
SPRT_RE = re.compile(rf"^\s*LLR:\s*(?P<llr>{_NUMBER}).*?\(\s*(?P<lower>{_NUMBER})\s*,\s*(?P<upper>{_NUMBER})\s*\)", re.IGNORECASE)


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


def validate_harness_checkout(expected_sha: str, checked_out_sha: str) -> str:
    """Pin the benchmark harness independently from the two engine revisions."""
    validate_sha(expected_sha)
    validate_sha(checked_out_sha)
    if expected_sha != checked_out_sha:
        raise ValueError(
            f"Benchmark harness checkout mismatch: HEAD={checked_out_sha}, expected {expected_sha}"
        )
    return checked_out_sha


def resolve_commit(value: str) -> str:
    validate_sha(value)
    resolved = _run_git("rev-parse", "--verify", f"{value}^{{commit}}")
    if resolved != value:
        raise ValueError(f"Commit resolution changed the supplied SHA: {value} -> {resolved}")
    return resolved


def add_verified_worktree(
    worktree: Path, commit_sha: str, *, repository: Path = ROOT
) -> Path:
    """Create a clean detached worktree pinned to one exact commit."""
    repository = repository.resolve()
    worktree = worktree.resolve()
    _run_git("worktree", "add", "--detach", str(worktree), commit_sha, cwd=repository)
    try:
        actual_sha = _run_git("rev-parse", "HEAD", cwd=worktree)
        if actual_sha != commit_sha:
            raise ValueError(
                f"Worktree {worktree} resolved to {actual_sha}, expected {commit_sha}"
            )
        status = _run_git("status", "--porcelain", cwd=worktree)
        if status:
            raise ValueError(
                f"Worktree {worktree} is not clean after checkout: {status}"
            )
    except Exception:
        try:
            _run_git("worktree", "remove", "--force", str(worktree), cwd=repository)
        except (OSError, subprocess.CalledProcessError):
            pass
        raise
    return worktree


def remove_engine_worktrees(
    worktrees: list[Path], *, repository: Path = ROOT
) -> list[str]:
    """Remove detached engine worktrees and prune stale Git metadata."""
    warnings: list[str] = []
    repository = repository.resolve()
    for worktree in reversed(worktrees):
        try:
            _run_git("worktree", "remove", "--force", str(worktree), cwd=repository)
        except (OSError, subprocess.CalledProcessError) as exc:
            warnings.append(f"Could not remove worktree {worktree}: {exc}")
    try:
        _run_git("worktree", "prune", cwd=repository)
    except (OSError, subprocess.CalledProcessError) as exc:
        warnings.append(f"Could not prune Git worktree metadata: {exc}")
    return warnings



def git_blob_sha(content: bytes) -> str:
    """Return the Git SHA-1 for a blob payload."""
    header = b"blob " + str(len(content)).encode("ascii") + bytes((0,))
    return hashlib.sha1(header + content).hexdigest()


def apply_shared_protocol_overlay(
    baseline_worktree: Path,
    candidate_worktree: Path,
    overlay_source: Path,
    *,
    baseline_uci_blob_sha: str,
    candidate_uci_blob_sha: str,
) -> dict[str, object]:
    """Apply the exact same UCI-only repair to two pinned, originally identical protocols."""
    if baseline_uci_blob_sha != candidate_uci_blob_sha:
        raise ValueError(
            "Refusing protocol overlay: pinned baseline and candidate UCI blobs differ"
        )

    relative_path = Path("pychess_engine/uci.py")
    targets = [
        baseline_worktree / relative_path,
        candidate_worktree / relative_path,
    ]
    for target in targets:
        if not target.is_file():
            raise FileNotFoundError(f"Pinned engine protocol file is missing: {target}")
        actual_blob = git_blob_sha(target.read_bytes())
        if actual_blob != baseline_uci_blob_sha:
            raise ValueError(
                f"Pinned protocol content mismatch at {target}: "
                f"{actual_blob} != {baseline_uci_blob_sha}"
            )

    overlay_content = Path(overlay_source).read_bytes()
    if not overlay_content:
        raise ValueError("Protocol overlay source is empty")
    overlay_blob_sha = git_blob_sha(overlay_content)
    overlay_sha256 = hashlib.sha256(overlay_content).hexdigest()

    for target in targets:
        target.write_bytes(overlay_content)
        if target.read_bytes() != overlay_content:
            raise ValueError(f"Protocol overlay verification failed at {target}")

    return {
        "path": relative_path.as_posix(),
        "baseline_original_blob_sha": baseline_uci_blob_sha,
        "candidate_original_blob_sha": candidate_uci_blob_sha,
        "original_blobs_identical": True,
        "overlay_blob_sha": overlay_blob_sha,
        "overlay_sha256": overlay_sha256,
        "applied_to_both": True,
    }
def _canonical_fastchess_fen(fen: str) -> str:
    """Return the shared four-field, legal-en-passant position identity."""
    return canonical_epd_identity(fen)


def build_opening_epd(seed: int = DEFAULT_OPENING_SEED) -> tuple[list[str], list[dict[str, object]]]:
    """Build a deterministic 640-position EPD suite checked by python-chess and PyChess."""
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
                    "fastchess_start_fen": board.fen(en_passant="legal"),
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
        "-concurrency", "1", "-maxmoves", str(MAX_MOVES), "-report", "penta=true", "-sprt", f"elo0={elo0}", f"elo1={elo1}",
        f"alpha={alpha}", f"beta={beta}", "model=logistic", "-strict",
        "-event", f"PyChess_AB_{label}", "-pgnout", f"file={output_dir / 'games.pgn'}",
        "notation=uci", "nodes=true", "nps=true", "pv=true", "timeleft=true",
        "hashfull=true", "latency=true", "append=false",
        "-events", f"file={output_dir / 'events.ndjson'}", "info=true", "interval=250",
        "-show-latency", "-log", f"file={output_dir / 'fastchess.log'}",
        "level=info", "append=false", "engine=true"])
    return command
def _fastchess_itp(f, a: float, b: float, f_a: float, f_b: float) -> float:
    """Match the ITP parameters and stopping tolerance in Fastchess v1.8.3-alpha."""
    if f_a > 0.0:
        a, b = b, a
        f_a, f_b = f_b, f_a
    if not f_a < 0.0 < f_b:
        raise ValueError("Fastchess ITP root solver was not bracketed")
    epsilon, k1, k2, n0 = 1e-3, 0.1, 2.0, 0.99
    n_half = math.ceil(math.log2(abs(b - a) / (2.0 * epsilon)))
    n_max = n_half + n0
    iteration = 0
    while abs(b - a) > 2.0 * epsilon:
        x_half = (a + b) / 2.0
        radius = epsilon * (2.0 ** (n_max - iteration)) - (b - a) / 2.0
        delta = k1 * (b - a) ** k2
        x_f = (f_b * a - f_a * b) / (f_b - f_a)
        sigma = (x_half - x_f) / abs(x_half - x_f)
        x_t = x_f + sigma * delta if delta <= abs(x_half - x_f) else x_half
        x_itp = x_t if abs(x_t - x_half) <= radius else x_half - sigma * radius
        f_itp = f(x_itp)
        if f_itp == 0.0:
            a = b = x_itp
        elif math.copysign(1.0, f_itp) < 0.0:
            a, f_a = x_itp, f_itp
        else:
            b, f_b = x_itp, f_itp
        iteration += 1
        if iteration > 256:
            raise RuntimeError("Fastchess ITP solver exceeded its expected iteration bound")
    return (a + b) / 2.0


def _fastchess_logistic_mle(
    probabilities: list[float],
    target_score: float,
    scores: tuple[float, ...] = (0.0, 0.25, 0.5, 0.75, 1.0),
) -> list[float]:
    """Mirror Fastchess's logistic MLE for the configured discrete score bins."""
    if len(probabilities) != len(scores) or len(scores) < 3:
        raise ValueError("SPRT probabilities and score bins must have equal lengths >= 3")
    if not 0.0 < target_score < 1.0:
        raise ValueError("SPRT target score must be strictly between 0 and 1")
    def derivative(theta: float) -> float:
        return sum(
            probability * (score - target_score) /
            (1.0 + theta * (score - target_score))
            for score, probability in zip(scores, probabilities)
        )
    theta = _fastchess_itp(
        derivative,
        -1.0 / (scores[-1] - target_score),
        -1.0 / (scores[0] - target_score),
        math.inf,
        -math.inf,
    )
    return [
        probability / (1.0 + theta * (score - target_score))
        for score, probability in zip(scores, probabilities)
    ]


def all_wins_sprt_llr(
    rounds: int, *, elo0: float = 0.0, elo1: float = 2.0,
    alpha: float = 0.05, beta: float = 0.05,
) -> float:
    """Return Fastchess logistic-pentanomial LLR for all candidate-win pairs."""
    if isinstance(rounds, bool) or not isinstance(rounds, int) or rounds < 1:
        raise ValueError("rounds must be a positive integer")
    if not elo0 < elo1:
        raise ValueError("elo0 must be lower than elo1")
    if not (0.0 < alpha < 1.0 and 0.0 < beta < 1.0 and alpha + beta < 1.0):
        raise ValueError("alpha and beta must be in (0, 1) and sum to less than 1")
    scores = (0.0, 0.25, 0.5, 0.75, 1.0)
    # -repeat creates one pentanomial observation from two color-swapped games.
    # The four empty bins are regularized exactly as Fastchess regularize(int).
    counts = (
        SPRT_REGULARIZATION, SPRT_REGULARIZATION, SPRT_REGULARIZATION,
        SPRT_REGULARIZATION, float(rounds),
    )
    total = sum(counts)
    probabilities = [count / total for count in counts]
    score0 = 1.0 / (1.0 + 10.0 ** (-elo0 / 400.0))
    score1 = 1.0 / (1.0 + 10.0 ** (-elo1 / 400.0))
    mle0 = _fastchess_logistic_mle(probabilities, score0, scores)
    mle1 = _fastchess_logistic_mle(probabilities, score1, scores)
    return sum(count * (math.log(p1) - math.log(p0)) for count, p0, p1 in zip(counts, mle0, mle1))


def all_losses_sprt_llr(
    rounds: int, *, elo0: float = 0.0, elo1: float = 2.0,
    alpha: float = 0.05, beta: float = 0.05,
) -> float:
    """Return Fastchess logistic-pentanomial LLR for all candidate-loss pairs."""
    if isinstance(rounds, bool) or not isinstance(rounds, int) or rounds < 1:
        raise ValueError("rounds must be a positive integer")
    if not elo0 < elo1:
        raise ValueError("elo0 must be lower than elo1")
    if not (0.0 < alpha < 1.0 and 0.0 < beta < 1.0 and alpha + beta < 1.0):
        raise ValueError("alpha and beta must be in (0, 1) and sum to less than 1")
    scores = (0.0, 0.25, 0.5, 0.75, 1.0)
    # An all-losses paired sample occupies LL; the remaining four bins are empty.
    counts = (
        float(rounds), SPRT_REGULARIZATION, SPRT_REGULARIZATION,
        SPRT_REGULARIZATION, SPRT_REGULARIZATION,
    )
    total = sum(counts)
    probabilities = [count / total for count in counts]
    score0 = 1.0 / (1.0 + 10.0 ** (-elo0 / 400.0))
    score1 = 1.0 / (1.0 + 10.0 ** (-elo1 / 400.0))
    mle0 = _fastchess_logistic_mle(probabilities, score0, scores)
    mle1 = _fastchess_logistic_mle(probabilities, score1, scores)
    return sum(count * (math.log(p1) - math.log(p0)) for count, p0, p1 in zip(counts, mle0, mle1))


def minimum_rounds_for_h0(
    *, elo0: float = 0.0, elo1: float = 2.0,
    alpha: float = 0.05, beta: float = 0.05, max_rounds: int = 640,
) -> int:
    """Find the first paired-round cap whose all-losses Fastchess LLR reaches H0."""
    if isinstance(max_rounds, bool) or not isinstance(max_rounds, int) or max_rounds < 1:
        raise ValueError("max_rounds must be a positive integer")
    lower_bound = math.log(beta / (1.0 - alpha))
    for rounds in range(1, max_rounds + 1):
        if all_losses_sprt_llr(rounds, elo0=elo0, elo1=elo1, alpha=alpha, beta=beta) <= lower_bound:
            return rounds
    return max_rounds + 1
def minimum_rounds_for_h1(
    *, elo0: float = 0.0, elo1: float = 2.0,
    alpha: float = 0.05, beta: float = 0.05, max_rounds: int = 640,
) -> int:
    """Find the first paired-round cap whose Fastchess pentanomial LLR reaches H1 in the all-wins case."""
    if isinstance(max_rounds, bool) or not isinstance(max_rounds, int) or max_rounds < 1:
        raise ValueError("max_rounds must be a positive integer")
    upper_bound = math.log((1.0 - beta) / alpha)
    for rounds in range(1, max_rounds + 1):
        if all_wins_sprt_llr(rounds, elo0=elo0, elo1=elo1, alpha=alpha, beta=beta) >= upper_bound:
            return rounds
    return max_rounds + 1

def parse_sprt_summary(stdout: str) -> dict[str, object]:
    """Parse every standalone LLR summary and use the last one emitted by Fastchess."""
    matches: list[tuple[int, re.Match[str], str]] = []
    for line_number, line in enumerate(stdout.splitlines(), start=1):
        match = SPRT_RE.search(line)
        if match:
            matches.append((line_number, match, line.strip()))
    if not matches:
        return {
            "decision": "unavailable",
            "llr": None,
            "lower_bound": None,
            "upper_bound": None,
            "summary_count": 0,
            "summary_line": None,
            "summary_text": None,
        }
    line_number, match, summary_text = matches[-1]
    llr, lower, upper = (float(match.group(name)) for name in ("llr", "lower", "upper"))
    if not all(math.isfinite(value) for value in (llr, lower, upper)) or lower >= upper:
        decision = "inconclusive"
    elif llr <= lower:
        decision = "h0_accepted"
    elif llr >= upper:
        decision = "h1_accepted"
    else:
        decision = "inconclusive"
    return {
        "decision": decision,
        "llr": llr,
        "lower_bound": lower,
        "upper_bound": upper,
        "summary_count": len(matches),
        "summary_line": line_number,
        "summary_text": summary_text,
    }


def summarize_strength_status(
    experiments: dict[str, object],
    measurement_valid: bool,
    *,
    smoke_test: bool,
    decision_logic_changed: bool,
    rounds: int,
    minimum_h1_rounds: int = MIN_STRENGTH_ROUNDS,
    minimum_h0_rounds: int = MIN_H0_STRENGTH_ROUNDS,
) -> str:
    """Gate each accepted SPRT boundary on its matching Fastchess reachability floor."""
    if not measurement_valid:
        return "not_evaluable_invalid_measurement"
    if smoke_test or not decision_logic_changed:
        return "not_evaluable_smoke_or_no_engine_change"
    if set(experiments) != {"fixed_nodes", "fixed_time"}:
        return "inconclusive_or_unavailable"
    decisions_by_mode = {
        mode: experiments[mode].get("sprt", {}).get("decision", "unavailable")
        for mode in ("fixed_nodes", "fixed_time")
    }
    completed_by_mode = {
        mode: experiments[mode].get("rounds_completed")
        for mode in ("fixed_nodes", "fixed_time")
    }
    floors = {"h1_accepted": minimum_h1_rounds, "h0_accepted": minimum_h0_rounds}
    for mode, decision in decisions_by_mode.items():
        decision_floor = floors.get(decision)
        if decision_floor is None:
            continue
        completed = completed_by_mode[mode]
        if (
            rounds < decision_floor
            or isinstance(completed, bool)
            or not isinstance(completed, int)
            or completed < decision_floor
        ):
            return "not_evaluable_below_sprt_reachability_floor"
    decisions = [decisions_by_mode[mode] for mode in ("fixed_nodes", "fixed_time")]
    if all(decision == "h1_accepted" for decision in decisions):
        return "candidate_h1_accepted_in_both_modes"
    if all(decision == "h0_accepted" for decision in decisions):
        return "h0_accepted_in_both_modes"
    if "h0_accepted" in decisions and "h1_accepted" in decisions:
        return "conflicting_sprt_decisions_between_modes"
    return "inconclusive_or_unavailable"

def _parse_uci_pgn_file(path: Path) -> tuple[dict[int, dict[str, object]], list[str]]:
    """Read Fastchess UCI-notation PGN without interpreting UCI tokens as SAN."""
    errors: list[str] = []
    games: dict[int, dict[str, object]] = {}
    if not path.is_file() or path.stat().st_size == 0:
        return games, ["Fastchess PGN file is missing or empty"]
    pgn_text = path.read_text(encoding="utf-8", errors="replace")
    blocks = re.split(r"(?=^\[Event\s)", pgn_text, flags=re.MULTILINE)
    result_tokens = {"1-0", "0-1", "1/2-1/2", "*"}
    uci_pattern = re.compile(r"^[a-h][1-8][a-h][1-8][qrbn]?$", re.IGNORECASE)
    for block_index, block in enumerate(blocks, start=1):
        if not block.strip():
            continue
        header_text, separator, movetext = block.partition("\n\n")
        if not separator:
            errors.append(f"PGN block {block_index} has no header/movetext separator")
            continue
        headers: dict[str, str] = {}
        for line in header_text.splitlines():
            if not line.strip():
                continue
            tag = re.match(r'^\[([A-Za-z0-9_]+)\s+"((?:\\.|[^"])*)"\]\s*$', line.strip())
            if not tag:
                errors.append(f"Malformed PGN header in block {block_index}: {line!r}")
                continue
            key, value = tag.group(1), tag.group(2)
            if key in headers:
                errors.append(f"Duplicate PGN header {key!r} in block {block_index}")
            headers[key] = value.replace(r'\"', '"').replace(r'\\', '\\')
        try:
            game_id = int(headers["GameId"])
        except (KeyError, ValueError):
            errors.append(f"PGN block {block_index} has no valid GameId")
            continue
        if game_id in games:
            errors.append(f"Duplicate PGN GameId {game_id}")
            continue
        movetext = re.sub(r"\{[^}]*\}", " ", movetext, flags=re.DOTALL)
        movetext = re.sub(r"(?m);[^\r\n]*", " ", movetext)
        moves: list[str] = []
        movetext_results: list[str] = []
        for raw_token in movetext.split():
            token = re.sub(r"^\d+\.(?:\.\.)?", "", raw_token)
            if not token or token.startswith("$"):
                continue
            if token in result_tokens:
                movetext_results.append(token)
                continue
            if token in {"!", "?", "!!", "??", "!?", "?!"}:
                continue
            if uci_pattern.fullmatch(token):
                moves.append(token.lower())
            else:
                errors.append(f"PGN game {game_id} contains unsupported or malformed UCI token {raw_token!r}")
        try:
            ply_count = int(headers["PlyCount"])
        except (KeyError, ValueError):
            errors.append(f"PGN game {game_id} has no valid PlyCount header")
            ply_count = -1
        if ply_count != len(moves):
            errors.append(f"PGN game {game_id} PlyCount header {ply_count} does not match {len(moves)} movetext moves")
        if len(movetext_results) != 1:
            errors.append(f"PGN game {game_id} must contain exactly one movetext result token")
        games[game_id] = {"headers": headers, "moves": moves, "movetext_result": movetext_results[-1] if movetext_results else None, "block_index": block_index}
    if not games:
        errors.append("PGN contains no parseable games")
    return games, errors




def is_valid_maxmoves_adjudication(finished: dict[str, object]) -> bool:
    """Match this harness's exact Fastchess -maxmoves 200 event contract."""
    reason = finished.get("reason")
    plies = finished.get("plies")
    return (
        finished.get("termination") == "adjudication"
        and finished.get("result") == "1/2-1/2"
        and isinstance(plies, int)
        and not isinstance(plies, bool)
        and plies == MAX_MOVES * 2
        and isinstance(reason, str)
        and reason == "Draw by adjudication"
    )


def is_fastchess_insufficient_material(board: chess.Board) -> bool:
    """Mirror Fastchess v1.8.3-alpha Board::isInsufficientMaterial exactly."""
    piece_count = len(board.piece_map())
    if piece_count == 2:
        return True
    if piece_count == 3:
        return any(
            board.pieces(piece_type, color)
            for piece_type in (chess.BISHOP, chess.KNIGHT)
            for color in (chess.WHITE, chess.BLACK)
        )
    if piece_count == 4:
        white_bishops = board.pieces(chess.BISHOP, chess.WHITE)
        black_bishops = board.pieces(chess.BISHOP, chess.BLACK)

        def same_square_color(squares) -> bool:
            values = {
                (chess.square_file(square) + chess.square_rank(square)) & 1
                for square in squares
            }
            return len(values) == 1

        if white_bishops and black_bishops:
            if same_square_color((next(iter(white_bishops)), next(iter(black_bishops)))):
                return True
        if len(white_bishops) == 2 and same_square_color(white_bishops):
            return True
        if len(black_bishops) == 2 and same_square_color(black_bishops):
            return True
    return False

def validate_replayed_game_outcome(
    board: chess.Board, finished: dict[str, object], game_id: int
) -> list[str]:
    """Match the final result and reason to Fastchess's pinned Board::isGameOver order."""
    errors: list[str] = []
    result = finished.get("result")
    reason = finished.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        return [f"Game {game_id} has no termination reason"]
    reason_text = reason

    expected_result: str | None = None
    expected_reason: str | None = None

    # Fastchess v1.8.3-alpha checks the current half-move clock first;
    # checkmate takes precedence inside getHalfMoveDrawType().
    if board.halfmove_clock >= 100:
        if board.is_checkmate():
            expected_result = "0-1" if board.turn == chess.WHITE else "1-0"
            expected_reason = "Black mates" if board.turn == chess.WHITE else "White mates"
        else:
            expected_result = "1/2-1/2"
            expected_reason = "Draw by fifty moves rule"
    elif is_fastchess_insufficient_material(board):
        expected_result = "1/2-1/2"
        expected_reason = "Draw by insufficient mating material"
    elif board.is_repetition(3):
        expected_result = "1/2-1/2"
        expected_reason = "Draw by 3-fold repetition"
    elif board.is_checkmate():
        expected_result = "0-1" if board.turn == chess.WHITE else "1-0"
        expected_reason = "Black mates" if board.turn == chess.WHITE else "White mates"
    elif board.is_stalemate():
        expected_result = "1/2-1/2"
        expected_reason = "Draw by stalemate"

    if expected_result is not None:
        if result != expected_result:
            errors.append(
                f"Game {game_id} result {result!r} conflicts with final board outcome "
                f"{expected_reason!r} ({expected_result})"
            )
        if reason_text != expected_reason:
            errors.append(
                f"Game {game_id} termination reason {reason!r} does not match "
                f"the final Fastchess board outcome ({expected_reason})"
            )
        return errors

    # This harness configures Fastchess -maxmoves 200. It is considered
    # only when no chess-rule terminal condition already applies.
    if is_valid_maxmoves_adjudication(finished):
        return errors

    errors.append(
        f"Game {game_id} result {result!r} is not supported by the replayed final position "
        f"or recognized termination reason {reason!r}"
    )
    return errors


def _candidate_game_outcome(
    started: dict[str, object], finished: dict[str, object],
) -> tuple[str, str] | None:
    """Return (candidate color, candidate W/D/L) from Fastchess's White result."""
    white, black = started.get("white"), started.get("black")
    result = finished.get("result")
    if white == "PyChess-candidate":
        color = "white"
        outcome = {"1-0": "W", "0-1": "L", "1/2-1/2": "D"}.get(result)
    elif black == "PyChess-candidate":
        color = "black"
        outcome = {"1-0": "L", "0-1": "W", "1/2-1/2": "D"}.get(result)
    else:
        return None
    return (color, outcome) if outcome is not None else None


def summarize_paired_results(
    completed_rounds: dict[int, list[dict[str, object]]],
    starts_by_id: dict[int, dict[str, object]],
    finishes_by_id: dict[int, dict[str, object]],
) -> dict[str, object]:
    """Summarize candidate W/D/L, color split, and Fastchess pentanomial bins."""
    game_wdl = {key: 0 for key in ("wins", "draws", "losses")}
    color_wdl = {
        color: {key: 0 for key in ("wins", "draws", "losses")}
        for color in ("white", "black")
    }
    outcome_keys = {"W": "wins", "D": "draws", "L": "losses"}
    for game_id, started in starts_by_id.items():
        finished = finishes_by_id.get(game_id)
        if finished is None:
            continue
        candidate_result = _candidate_game_outcome(started, finished)
        if candidate_result is None:
            continue
        color, outcome = candidate_result
        game_wdl[outcome_keys[outcome]] += 1
        color_wdl[color][outcome_keys[outcome]] += 1

    penta_counts = {key: 0 for key in ("LL", "LD", "WL_DD", "WD", "WW")}
    pair_results: list[dict[str, object]] = []
    score = {"L": 0.0, "D": 0.5, "W": 1.0}
    category_by_score = {0.0: "LL", 0.25: "LD", 0.5: "WL_DD", 0.75: "WD", 1.0: "WW"}
    for round_number, pair in sorted(completed_rounds.items()):
        outcomes_by_color: dict[str, str] = {}
        for started in pair:
            game_id = started.get("game")
            if not isinstance(game_id, int):
                continue
            finished = finishes_by_id.get(game_id)
            if finished is None:
                continue
            candidate_result = _candidate_game_outcome(started, finished)
            if candidate_result is None:
                continue
            color, outcome = candidate_result
            if color in outcomes_by_color:
                continue
            outcomes_by_color[color] = outcome
        if set(outcomes_by_color) != {"white", "black"}:
            continue
        pair_score = (score[outcomes_by_color["white"]] + score[outcomes_by_color["black"]]) / 2.0
        category = category_by_score[pair_score]
        penta_counts[category] += 1
        pair_results.append({
            "round": round_number,
            "start_fen": pair[0].get("start_fen"),
            "candidate_white": outcomes_by_color["white"],
            "candidate_black": outcomes_by_color["black"],
            "pentanomial_bin": category,
            "candidate_pair_score": pair_score,
        })
    total_games = sum(game_wdl.values())
    candidate_points = game_wdl["wins"] + 0.5 * game_wdl["draws"]
    return {
        "candidate_game_wdl": game_wdl,
        "candidate_color_wdl": color_wdl,
        "candidate_draw_rate": game_wdl["draws"] / total_games if total_games else None,
        "candidate_game_score_pct": 100.0 * candidate_points / total_games if total_games else None,
        "pentanomial_counts": penta_counts,
        "pair_results": pair_results,
    }


def summarize_opening_strata(
    pair_results: list[dict[str, object]], opening_metadata: list[dict[str, object]],
) -> dict[str, object]:
    """Report per-family and randomized-order quartile outcomes for bias checks."""
    family_by_fen = {
        _canonical_fastchess_fen(str(item["fastchess_start_fen"])): str(item["opening_family"])
        for item in opening_metadata
    }
    grouped: dict[str, list[dict[str, object]]] = {}
    for pair in pair_results:
        fen = pair.get("start_fen")
        try:
            family = family_by_fen.get(_canonical_fastchess_fen(str(fen)), "unmatched")
        except (TypeError, ValueError):
            family = "unmatched"
        grouped.setdefault(family, []).append(pair)

    def summarize(items: list[dict[str, object]]) -> dict[str, object]:
        counts = {key: 0 for key in ("LL", "LD", "WL_DD", "WD", "WW")}
        for item in items:
            category = item.get("pentanomial_bin")
            if category in counts:
                counts[category] += 1
        score_total = sum(float(item.get("candidate_pair_score", 0.0)) for item in items)
        return {
            "pairs": len(items),
            "candidate_score_pct": 100.0 * score_total / len(items) if items else None,
            "pentanomial_counts": counts,
        }

    ordered = sorted(pair_results, key=lambda item: int(item["round"]))
    quartiles: dict[str, object] = {}
    for index in range(4):
        chunk = [
            item for position, item in enumerate(ordered)
            if min(3, position * 4 // max(1, len(ordered))) == index
        ]
        quartiles[f"Q{index + 1}"] = summarize(chunk)
    return {
        "by_opening_family": {family: summarize(items) for family, items in sorted(grouped.items())},
        "by_randomized_order_quartile": quartiles,
        "unmatched_pair_count": len(grouped.get("unmatched", [])),
    }


def validate_fastchess_result(
    output_dir: Path, *, returncode: int | None, stdout: str, stderr: str,
    minimum_h1_rounds: int | None = None, minimum_h0_rounds: int | None = None,
) -> dict[str, object]:
    """Validate complete move-by-move agreement among NDJSON, PGN and legal chess state."""
    errors: list[str] = []
    warnings = [
        line.strip()
        for source in (stdout, stderr)
        for line in source.splitlines()
        if re.search(r"\bwarning\b|^\s*WARN(?:\s|;|\])", line, re.IGNORECASE)
    ]
    log_path = output_dir / "fastchess.log"
    if log_path.is_file():
        warnings.extend(
            line.strip()
            for line in log_path.read_text(encoding="utf-8", errors="replace").splitlines()
            if re.search(r"\[WARN\s*\]|\bwarning\b", line, re.IGNORECASE)
        )
    if returncode != 0:
        errors.append(f"Fastchess exited with return code {returncode!r}")
    if warnings:
        errors.append(f"Fastchess emitted {len(warnings)} warning(s)")

    event_path = output_dir / "events.ndjson"
    events: list[dict[str, object]] = []
    if not event_path.is_file():
        errors.append("Fastchess NDJSON event file is missing")
    else:
        for line_number, raw in enumerate(event_path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if not raw.strip():
                continue
            try:
                event = json.loads(raw)
            except json.JSONDecodeError as exc:
                errors.append(f"Malformed NDJSON line {line_number}: {exc.msg}")
                continue
            if not isinstance(event, dict) or not isinstance(event.get("event"), str):
                errors.append(f"Invalid NDJSON event shape at line {line_number}")
                continue
            events.append(event)
    if not events:
        errors.append("Fastchess NDJSON event stream is empty")

    tournament_started = [event for event in events if event["event"] == "tournament_started"]
    tournament_finished = [event for event in events if event["event"] == "tournament_finished"]
    if len(tournament_started) != 1:
        errors.append(f"Expected one tournament_started event, found {len(tournament_started)}")
    if len(tournament_finished) != 1:
        errors.append(f"Expected one tournament_finished event, found {len(tournament_finished)}")
    finish_reason = tournament_finished[-1].get("reason") if tournament_finished else None
    if tournament_finished and finish_reason not in ("completed", "sprt_h0", "sprt_h1"):
        errors.append(f"Fastchess tournament did not finish normally or at an SPRT boundary: reason={finish_reason!r}")

    starts = [event for event in events if event["event"] == "game_started"]
    finishes = [event for event in events if event["event"] == "game_finished"]
    aborted = [event for event in events if event["event"] == "game_aborted"]
    if aborted:
        errors.append(f"Fastchess reported {len(aborted)} aborted game(s)")

    starts_by_id: dict[int, dict[str, object]] = {}
    for event in starts:
        game_id = event.get("game")
        if not isinstance(game_id, int) or game_id in starts_by_id:
            errors.append(f"Invalid or duplicate game_started id {game_id!r}")
            continue
        starts_by_id[game_id] = event
        if {event.get("white"), event.get("black")} != {"PyChess-candidate", "PyChess-baseline"}:
            errors.append(f"Game {game_id} does not contain both expected engines")
        if not isinstance(event.get("start_fen"), str):
            errors.append(f"Game {game_id} has no start_fen")

    finishes_by_id: dict[int, dict[str, object]] = {}
    for event in finishes:
        game_id = event.get("game")
        if not isinstance(game_id, int) or game_id in finishes_by_id:
            errors.append(f"Invalid or duplicate game_finished id {game_id!r}")
            continue
        finishes_by_id[game_id] = event
        if event.get("pgn_game_id") != game_id:
            errors.append(f"Game {game_id} has mismatched PGN game id")
        if event.get("result") not in ("1-0", "0-1", "1/2-1/2"):
            errors.append(f"Game {game_id} has invalid result {event.get('result')!r}")
        if event.get("termination") != "normal" and not is_valid_maxmoves_adjudication(event):
            errors.append(f"Game {game_id} has non-normal termination {event.get('termination')!r}: {event.get('reason', '')}")
        plies = event.get("plies")
        if not isinstance(plies, int) or isinstance(plies, bool) or plies < 1:
            errors.append(f"Game {game_id} has invalid finished plies value {plies!r}")

    if set(starts_by_id) != set(finishes_by_id):
        errors.append("Started and finished game IDs do not match")
    if len(finishes) < 2 or len(finishes) % 2:
        errors.append(f"Expected complete color-swapped pairs; found {len(finishes)} finished games")

    total_games = None
    if tournament_started:
        metadata = tournament_started[0]
        total_games = metadata.get("total_games")
        if not isinstance(total_games, int) or isinstance(total_games, bool) or total_games < len(finishes):
            errors.append(f"Invalid tournament total_games value {total_games!r}")
        if metadata.get("sprt") is not True:
            errors.append("Fastchess metadata does not confirm SPRT")
        if metadata.get("engines") != ["PyChess-candidate", "PyChess-baseline"]:
            errors.append(f"Unexpected Fastchess engine order {metadata.get('engines')!r}")

    rounds: dict[int, list[dict[str, object]]] = {}
    for event in starts:
        round_number = event.get("round")
        if not isinstance(round_number, int):
            errors.append(f"Invalid round number for game {event.get('game')!r}")
            continue
        rounds.setdefault(round_number, []).append(event)
    for round_number, pair in rounds.items():
        if len(pair) != 2:
            errors.append(f"Round {round_number} contains {len(pair)} games; expected 2")
            continue
        first, second = sorted(pair, key=lambda item: int(item.get("game", 0)))
        if first.get("white") != second.get("black") or first.get("black") != second.get("white"):
            errors.append(f"Round {round_number} did not swap engine colors")
        if first.get("start_fen") != second.get("start_fen"):
            errors.append(f"Round {round_number} did not use the same opening for both colors")

    # Count only rounds whose two color-swapped games both emitted game_finished.
    # The start-event round map is not itself evidence that a pair completed.
    completed_rounds = {
        round_number: pair
        for round_number, pair in rounds.items()
        if len(pair) == 2
        and all(
            isinstance(game.get("game"), int)
            and game.get("game") in finishes_by_id
            for game in pair
        )
    }

    moves_by_game: dict[int, list[dict[str, object]]] = {}
    for event in events:
        if event["event"] != "move":
            continue
        game_id = event.get("game")
        if not isinstance(game_id, int) or game_id not in starts_by_id:
            errors.append(f"Move event refers to unknown game {game_id!r}")
            continue
        moves_by_game.setdefault(game_id, []).append(event)

    for game_id, finished in finishes_by_id.items():
        started = starts_by_id.get(game_id)
        if started is None:
            continue
        expected_plies = finished.get("plies")
        move_events = moves_by_game.get(game_id, [])
        if isinstance(expected_plies, int) and not isinstance(expected_plies, bool):
            observed_ply_numbers = [event.get("ply") for event in move_events]
            expected_ply_numbers = list(range(1, expected_plies + 1))
            if observed_ply_numbers != expected_ply_numbers:
                errors.append(
                    f"Game {game_id} NDJSON ply sequence {observed_ply_numbers!r} "
                    f"does not match finished plies 1..{expected_plies}"
                )
            if len(move_events) != expected_plies:
                errors.append(
                    f"Game {game_id} has {len(move_events)} NDJSON moves but game_finished.plies={expected_plies}"
                )
        try:
            board = chess.Board(started["start_fen"])
            if not board.is_valid():
                raise ValueError("starting FEN is not a valid chess position")
        except (KeyError, TypeError, ValueError) as exc:
            errors.append(f"Game {game_id} has invalid starting FEN: {exc}")
            continue
        for expected_ply, move_event in enumerate(move_events, start=1):
            if move_event.get("legal") is not True:
                errors.append(f"Game {game_id} ply {expected_ply} is not marked legal by Fastchess")
            expected_side = "white" if board.turn == chess.WHITE else "black"
            expected_engine = started.get(expected_side)
            if move_event.get("ply") != expected_ply:
                continue
            if move_event.get("side") != expected_side:
                errors.append(f"Game {game_id} ply {expected_ply} has incorrect side {move_event.get('side')!r}")
            if move_event.get("engine") != expected_engine:
                errors.append(f"Game {game_id} ply {expected_ply} is attributed to the wrong engine")
            move_text = move_event.get("move")
            try:
                if not isinstance(move_text, str):
                    raise ValueError("missing UCI move")
                move = chess.Move.from_uci(move_text)
                if not board.is_legal(move):
                    raise ValueError(f"illegal UCI move {move_text!r}")
                board.push(move)
            except ValueError as exc:
                errors.append(f"Game {game_id} ply {expected_ply} failed legal replay: {exc}")
                break
            resulting_fen = move_event.get("fen")
            if resulting_fen != board.fen(en_passant="legal"):
                errors.append(f"Game {game_id} ply {expected_ply} FEN does not match the replayed move")

    pgn_path = output_dir / "games.pgn"
    pgn_games, pgn_errors = _parse_uci_pgn_file(pgn_path)
    errors.extend(pgn_errors)
    if set(pgn_games) != set(finishes_by_id):
        errors.append("PGN GameId set does not match NDJSON finished games")
    for game_id, finished in finishes_by_id.items():
        pgn_game = pgn_games.get(game_id)
        started = starts_by_id.get(game_id)
        if pgn_game is None or started is None:
            continue
        headers = pgn_game["headers"]
        pgn_moves = pgn_game["moves"]
        expected_plies = finished.get("plies")
        if headers.get("Result") != finished.get("result") or pgn_game.get("movetext_result") != finished.get("result"):
            errors.append(f"PGN header/movetext result mismatch for game {game_id}")
        expected_pgn_termination = "adjudication" if is_valid_maxmoves_adjudication(finished) else "normal"
        if headers.get("Termination") != expected_pgn_termination:
            errors.append(
                f"PGN game {game_id} Termination header {headers.get('Termination')!r} "
                f"does not match expected {expected_pgn_termination!r}"
            )
        if headers.get("FEN") != started.get("start_fen"):
            errors.append(f"PGN starting FEN does not match game_started for game {game_id}")
        if pgn_game["headers"].get("White") != started.get("white") or pgn_game["headers"].get("Black") != started.get("black"):
            errors.append(f"PGN engine colors do not match game_started for game {game_id}")
        if isinstance(expected_plies, int) and len(pgn_moves) != expected_plies:
            errors.append(f"PGN game {game_id} has {len(pgn_moves)} moves but finished plies={expected_plies}")
        event_moves = [event.get("move") for event in moves_by_game.get(game_id, [])]
        if pgn_moves != event_moves:
            errors.append(f"PGN move sequence does not match NDJSON for game {game_id}")
        ply = 0
        replay_ok = True
        try:
            replay_board = chess.Board(started["start_fen"])
            for ply, move_text in enumerate(pgn_moves, start=1):
                move = chess.Move.from_uci(move_text)
                if not replay_board.is_legal(move):
                    raise ValueError(f"illegal move {move_text!r}")
                replay_board.push(move)
        except (TypeError, ValueError) as exc:
            replay_ok = False
            errors.append(f"PGN game {game_id} has illegal move sequence at ply {ply}: {exc}")
        if (
            replay_ok
            and isinstance(expected_plies, int)
            and not isinstance(expected_plies, bool)
            and len(pgn_moves) == expected_plies
            and pgn_moves == event_moves
        ):
            errors.extend(validate_replayed_game_outcome(replay_board, finished, game_id))
    pair_metrics = summarize_paired_results(completed_rounds, starts_by_id, finishes_by_id)
    sprt = parse_sprt_summary(stdout)
    sprt["tournament_finish_reason"] = finish_reason
    expected_sprt_decision = {"sprt_h0": "h0_accepted", "sprt_h1": "h1_accepted"}.get(finish_reason)
    if expected_sprt_decision and sprt["decision"] != expected_sprt_decision:
        errors.append(
            f"Fastchess finish reason {finish_reason!r} conflicts with last SPRT summary {sprt['decision']!r}"
        )
    decision_floor = (
        minimum_h1_rounds if expected_sprt_decision == "h1_accepted"
        else minimum_h0_rounds if expected_sprt_decision == "h0_accepted"
        else None
    )
    if decision_floor is not None and len(completed_rounds) < decision_floor:
        boundary = "H1" if expected_sprt_decision == "h1_accepted" else "H0"
        errors.append(
            f"Fastchess reported {boundary} after {len(completed_rounds)} completed paired rounds, "
            f"below the pentanomial {boundary} reachability floor of {decision_floor}"
        )
    if finish_reason == "completed" and sprt["decision"] in ("h0_accepted", "h1_accepted"):
        errors.append(
            f"Last SPRT summary {sprt['decision']!r} conflicts with scheduled-completion reason"
        )
    if isinstance(total_games, int) and len(finishes) < total_games and finish_reason not in ("sprt_h0", "sprt_h1"):
        errors.append(
            f"Tournament stopped after {len(finishes)} of {total_games} scheduled games without a matching SPRT finish reason"
        )
    return {
        "measurement_valid": not errors,
        "validation_status": "valid" if not errors else "invalid",
        "validation_errors": errors,
        "warning_count": len(warnings),
        "games_started": len(starts),
        "games_finished": len(finishes),
        "scheduled_games": total_games,
        "rounds_completed": len(completed_rounds),
        **pair_metrics,
        "game_results": {str(game_id): event.get("result") for game_id, event in finishes_by_id.items()},
        "game_terminations": {str(game_id): event.get("termination") for game_id, event in finishes_by_id.items()},
        "move_counts": {str(game_id): len(moves_by_game.get(game_id, [])) for game_id in starts_by_id},
        "sprt": sprt,
    }

def run_experiment(
    command: list[str], output_dir: Path, timeout_seconds: int, *,
    operation_id: str,
    minimum_h1_rounds: int | None = None, minimum_h0_rounds: int | None = None,
) -> dict[str, object]:
    output_dir.mkdir(parents=True, exist_ok=True)
    evidence_names = ("games.pgn", "events.ndjson", "fastchess.log", "stdout.txt", "stderr.txt")
    existing = [name for name in evidence_names if (output_dir / name).exists()]
    if existing:
        raise FileExistsError(
            "Refusing to overwrite existing benchmark evidence in "
            f"{output_dir}: {', '.join(existing)}"
        )

    started = time.monotonic()
    timed_out = False
    stdout_path = output_dir / "stdout.txt"
    stderr_path = output_dir / "stderr.txt"
    # Stream output to disk while Fastchess is alive. capture_output=True would
    # lose bytes still buffered in Python if the orchestration process is killed.
    with stdout_path.open("x", encoding="utf-8") as stdout_file, stderr_path.open(
        "x", encoding="utf-8"
    ) as stderr_file:
        with launch_fastchess(
            command,
            cwd=ROOT,
            output_dir=output_dir,
            operation_id=operation_id,
            stdout=stdout_file,
            stderr=stderr_file,
            text=True,
            env={**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1"},
        ) as process:
            try:
                returncode = process.wait(timeout=timeout_seconds)
            except subprocess.TimeoutExpired:
                timed_out = True
                # Fastchess handles SIGTERM by stopping workers and writing its config.
                process.send_signal(signal.SIGTERM)
                try:
                    returncode = process.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    process.kill()
                    returncode = process.wait()

    stdout = stdout_path.read_text(encoding="utf-8", errors="replace")
    stderr = stderr_path.read_text(encoding="utf-8", errors="replace")
    validation = validate_fastchess_result(
        output_dir, returncode=returncode, stdout=stdout, stderr=stderr,
        minimum_h1_rounds=minimum_h1_rounds, minimum_h0_rounds=minimum_h0_rounds,
    )
    if timed_out:
        validation["validation_errors"].append(f"Fastchess exceeded {timeout_seconds}-second timeout")
        validation["measurement_valid"] = False
        validation["validation_status"] = "invalid"
    elapsed_seconds = round(time.monotonic() - started, 3)
    decision = validation.get("sprt", {}).get("decision")
    finish_reason = validation.get("sprt", {}).get("tournament_finish_reason")
    return {
        "returncode": returncode, "run_succeeded": returncode == 0 and not timed_out, "timed_out": timed_out,
        "elapsed_seconds": elapsed_seconds,
        "stopping_elapsed_seconds": elapsed_seconds,
        "sprt_decision_time_seconds": elapsed_seconds if decision in ("h0_accepted", "h1_accepted") else None,
        "stopping_round": validation.get("rounds_completed", 0),
        "no_decision_at_cap": finish_reason == "completed" and decision == "inconclusive",
        "stdout_file": "stdout.txt", "stderr_file": "stderr.txt",
        "pgn_file": "games.pgn" if (output_dir / "games.pgn").exists() else None,
        "events_file": "events.ndjson" if (output_dir / "events.ndjson").exists() else None,
        "log_file": "fastchess.log" if (output_dir / "fastchess.log").exists() else None,
        **validation,
    }

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-sha", default=DEFAULT_BASELINE_SHA, help="Full baseline SHA (defaults to PR #23 head)")
    parser.add_argument("--candidate-sha", required=True, help="Full SHA of the candidate engine commit")
    parser.add_argument(
        "--harness-sha", default=None,
        help="Full SHA of the checkout containing this benchmark harness (defaults to current HEAD)",
    )
    parser.add_argument("--fastchess", required=True, type=Path, help="Path to the pinned Fastchess binary")
    parser.add_argument("--rounds", type=int, default=640, help="Maximum paired opening rounds; must make H1 reachable in the all-wins best case")
    parser.add_argument("--nodes-per-move", type=int, default=100_000)
    parser.add_argument("--time-control", default="10+1", help="Fastchess time control; 10+1 gives the Python engine more time to complete a scored search iteration")
    parser.add_argument("--hash-mb", type=int, default=32)
    parser.add_argument("--opening-seed", type=int, default=20261214)
    parser.add_argument("--elo0", type=float, default=0.0)
    parser.add_argument("--elo1", type=float, default=2.0)
    parser.add_argument("--alpha", type=float, default=0.05)
    parser.add_argument("--beta", type=float, default=0.05)
    parser.add_argument("--timeout-minutes", type=int, default=150)
    parser.add_argument("--smoke-test", action="store_true", help="Mark this run as operational smoke only; never infer strength")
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
        harness_sha = validate_harness_checkout(args.harness_sha or checked_out_sha, checked_out_sha)
        # Workflow downloads and output directories may be untracked in the
        # orchestration checkout. Engine processes run only from clean, pinned
        # worktrees below, so those files cannot contaminate either revision.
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
        if not (0 < args.alpha < 1 and 0 < args.beta < 1 and args.alpha + args.beta < 1):
            raise ValueError("--alpha and --beta must be in (0, 1) and sum to less than 1")
        max_available_rounds = len(OPENINGS) * OPENING_VARIANTS_PER_FAMILY
        minimum_h1_rounds = minimum_rounds_for_h1(
            elo0=args.elo0, elo1=args.elo1, alpha=args.alpha, beta=args.beta,
            max_rounds=max_available_rounds,
        )
        minimum_h0_rounds = minimum_rounds_for_h0(
            elo0=args.elo0, elo1=args.elo1, alpha=args.alpha, beta=args.beta,
            max_rounds=max_available_rounds,
        )
        minimum_required_rounds = max(minimum_h1_rounds, minimum_h0_rounds)
        if args.rounds < minimum_required_rounds and not args.smoke_test:
            raise ValueError(
                f"--rounds must be at least {minimum_required_rounds}: at {args.elo0:g}/"
                f"{args.elo1:g} Elo with alpha={args.alpha:g}, beta={args.beta:g}, "
                "the cap cannot reach both SPRT boundaries in their matching all-wins/all-losses best cases"
            )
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
        "schema_version": 2,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "repository": _run_git("remote", "get-url", "origin"),
        "baseline_sha": baseline_sha,
        "candidate_sha": candidate_sha,
        "harness_sha": harness_sha,
        "checked_out_sha": checked_out_sha,
        "harness_script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "changed_files": changed_files,
        "strength_related_files_changed": relevant_changed,
        "decision_logic_files_changed": decision_changed,
        "engine_runtime_files_changed": runtime_changed,
        "strength_source_sha256": {
            "baseline": None,
            "candidate": None,
        },
        "decision_logic_sha256": {
            "baseline": None,
            "candidate": None,
        },
        "all_engine_source_sha256": {
            "baseline": None,
            "candidate": None,
        },
        "source_isolation": (
            "Both engine revisions run from clean detached worktrees pinned to "
            "their exact commit SHAs; the caller checkout is not used as an engine directory."
        ),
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
            "opening_seed": args.opening_seed,
            "opening_families": len(OPENINGS),
            "variants_per_family": OPENING_VARIANTS_PER_FAMILY,
            "engine_order": ["candidate", "baseline"],
            "rounds_per_experiment": args.rounds,
            "games_scheduled_per_experiment": args.rounds * 2,
            "smoke_test": args.smoke_test,
            "minimum_completed_rounds_for_h1_acceptance": minimum_h1_rounds,
            "minimum_completed_rounds_for_h0_acceptance": minimum_h0_rounds,
            "sprt_pair_statistics": "pentanomial (Fastchess -report penta=true)",
            "minimum_scheduled_rounds_for_sprt_reachability": max(minimum_h1_rounds, minimum_h0_rounds),
            "all_wins_h1_reachability_llr_at_scheduled_rounds": all_wins_sprt_llr(
                args.rounds, elo0=args.elo0, elo1=args.elo1,
                alpha=args.alpha, beta=args.beta,
            ),
            "all_losses_h0_reachability_llr_at_scheduled_rounds": all_losses_sprt_llr(
                args.rounds, elo0=args.elo0, elo1=args.elo1,
                alpha=args.alpha, beta=args.beta,
            ),
            "games_per_round": 2,
            "color_swap": "Fastchess default paired repeat; -noswap is not set",
            "concurrency": 1,
            "hash_mb": args.hash_mb,
            "threads": 1,
            "own_book": False,
            "max_moves": MAX_MOVES,
            "sprt": {
                "model": "logistic",
                "elo0": args.elo0,
                "elo1": args.elo1,
                "alpha": args.alpha,
                "beta": args.beta,
            },
            "fixed_nodes_per_move": args.nodes_per_move,
            "fixed_time_control": args.time_control,
            "timeout_minutes_per_experiment": args.timeout_minutes,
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

    failed = False
    try:
        with tempfile.TemporaryDirectory(prefix="pychess-engine-ab-") as temporary:
            baseline_worktree = Path(temporary) / "baseline"
            candidate_worktree = Path(temporary) / "candidate"
            worktrees: list[Path] = []
            try:
                baseline_worktree = add_verified_worktree(baseline_worktree, baseline_sha)
                worktrees.append(baseline_worktree)
                candidate_worktree = add_verified_worktree(candidate_worktree, candidate_sha)
                worktrees.append(candidate_worktree)

                if not (baseline_worktree / "engine.py").is_file() or not (candidate_worktree / "engine.py").is_file():
                    raise FileNotFoundError("Both commits must contain engine.py")

                baseline_uci_blob_sha = _run_git(
                    "rev-parse", f"{baseline_sha}:pychess_engine/uci.py"
                )
                candidate_uci_blob_sha = _run_git(
                    "rev-parse", f"{candidate_sha}:pychess_engine/uci.py"
                )
                protocol_overlay = apply_shared_protocol_overlay(
                    baseline_worktree,
                    candidate_worktree,
                    ROOT / "pychess_engine" / "uci.py",
                    baseline_uci_blob_sha=baseline_uci_blob_sha,
                    candidate_uci_blob_sha=candidate_uci_blob_sha,
                )
                report["protocol_overlay"] = protocol_overlay

                report["strength_source_sha256"]["baseline"] = _hash_files(baseline_worktree, STRENGTH_FILES)
                report["strength_source_sha256"]["candidate"] = _hash_files(candidate_worktree, STRENGTH_FILES)
                report["decision_logic_sha256"]["baseline"] = _hash_files(baseline_worktree, DECISION_FILES)
                report["decision_logic_sha256"]["candidate"] = _hash_files(candidate_worktree, DECISION_FILES)
                report["all_engine_source_sha256"]["baseline"] = _hash_files(baseline_worktree, ALL_ENGINE_FILES)
                report["all_engine_source_sha256"]["candidate"] = _hash_files(candidate_worktree, ALL_ENGINE_FILES)

                for mode in ("fixed_nodes", "fixed_time"):
                    experiment_dir = output_dir / mode
                    command = build_fastchess_command(
                        fastchess, sys.executable, baseline_worktree, candidate_worktree,
                        output_dir / "openings.epd", experiment_dir,
                        mode=mode, rounds=args.rounds, nodes_per_move=args.nodes_per_move,
                        time_control=args.time_control, hash_mb=args.hash_mb, elo0=args.elo0,
                        elo1=args.elo1, alpha=args.alpha, beta=args.beta, opening_seed=args.opening_seed,
                    )
                    operation_descriptor = {
                        "kind": "engine-ab",
                        "baseline_sha": baseline_sha,
                        "candidate_sha": candidate_sha,
                        "mode": mode,
                        "protocol": report["protocol"],
                    }
                    operation_id = hashlib.sha256(
                        json.dumps(operation_descriptor, sort_keys=True, separators=(",", ":")).encode("utf-8")
                    ).hexdigest()
                    result = run_experiment(
                        command, experiment_dir, args.timeout_minutes * 60,
                        operation_id=operation_id,
                        minimum_h1_rounds=minimum_h1_rounds,
                        minimum_h0_rounds=minimum_h0_rounds,
                    )
                    result["command"] = command
                    result["strength_source_changed"] = (
                        report["strength_source_sha256"]["baseline"] != report["strength_source_sha256"]["candidate"]
                    )
                    result["decision_logic_changed"] = (
                        report["decision_logic_sha256"]["baseline"] != report["decision_logic_sha256"]["candidate"]
                    )
                    result["opening_stratification"] = summarize_opening_strata(
                        result.get("pair_results", []), opening_metadata
                    )
                    if result["opening_stratification"]["unmatched_pair_count"]:
                        result["validation_errors"].append(
                            f"{result['opening_stratification']['unmatched_pair_count']} completed pairs "
                            "could not be matched to the fixed opening-family metadata"
                        )
                        result["measurement_valid"] = False
                        result["validation_status"] = "invalid"
                    report["experiments"][mode] = result
                    if not result.get("measurement_valid"):
                        failed = True
            finally:
                cleanup_warnings = remove_engine_worktrees(worktrees)
                if cleanup_warnings:
                    failed = True
                    report["cleanup_warnings"] = cleanup_warnings
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        report["execution_error"] = str(exc)
        failed = True
    experiments = report.get("experiments", {})
    all_valid = len(experiments) == 2 and all(bool(item.get("measurement_valid")) for item in experiments.values())
    decision_logic_changed_flag = bool(decision_changed)
    completed_rounds_by_mode = {
        mode: int(experiments[mode].get("rounds_completed", 0))
        for mode in ("fixed_nodes", "fixed_time")
        if mode in experiments
    }
    report["completed_rounds_by_mode"] = completed_rounds_by_mode
    strength_exclusion_reasons: list[str] = []
    if not all_valid:
        strength_exclusion_reasons.append("invalid_or_incomplete_match_evidence")
    if args.smoke_test:
        strength_exclusion_reasons.append("smoke_test_run")
    if set(completed_rounds_by_mode) != {"fixed_nodes", "fixed_time"}:
        strength_exclusion_reasons.append("both_resource_modes_required")
    elif any(
        (
            experiments[mode].get("sprt", {}).get("decision") == "h1_accepted"
            and completed_rounds_by_mode.get(mode, 0) < minimum_h1_rounds
        )
        or (
            experiments[mode].get("sprt", {}).get("decision") == "h0_accepted"
            and completed_rounds_by_mode.get(mode, 0) < minimum_h0_rounds
        )
        for mode in ("fixed_nodes", "fixed_time")
    ):
        strength_exclusion_reasons.append("sprt_reachability_floor_not_met")
    if not decision_logic_changed_flag:
        strength_exclusion_reasons.append("no_engine_decision_logic_files_changed")
    strength_eligible = all_valid and not strength_exclusion_reasons
    report["measurement_status"] = "valid" if all_valid else "invalid"
    report["strength_eligible"] = strength_eligible
    report["strength_eligibility_reasons"] = strength_exclusion_reasons
    report["strength_status"] = summarize_strength_status(
        experiments, all_valid, smoke_test=args.smoke_test,
        decision_logic_changed=decision_logic_changed_flag, rounds=args.rounds,
        minimum_h1_rounds=minimum_h1_rounds, minimum_h0_rounds=minimum_h0_rounds,
    )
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
        "strength_eligible": report["strength_eligible"],
        "strength_eligibility_reasons": report["strength_eligibility_reasons"],
        "strength_status": report["strength_status"],
        "experiments": report["experiments"],
        "report": str(report_path),
    }, ensure_ascii=False, indent=2))
    return 2 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
