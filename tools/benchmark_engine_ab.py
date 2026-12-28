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

MAX_MOVES = 200
EXPECTED_BASELINE_SHA = "46fb08640ad8aeb71535875b72ebea3f18b9b24b"
DEFAULT_BASELINE_SHA = EXPECTED_BASELINE_SHA
MODE_TIMEOUT_MINUTES = {"fixed_nodes": 285, "fixed_time": 210}
MAX_EXPERIMENT_TIMEOUT_MINUTES = 285
EVIDENCE_FILENAMES = ("openings.epd", "games.pgn", "events.ndjson", "fastchess.log", "stdout.txt", "stderr.txt")

# Event names emitted by the pinned Fastchess NDJSON event stream. Keep this
# allowlist explicit so schema extensions cannot silently enter evidence.
FASTCHESS_EVENT_TYPES = frozenset({
    "tournament_started",
    "game_started",
    "move",
    "game_finished",
    "game_aborted",
    "tournament_finished",
})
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


def validate_baseline_sha(value: str) -> str:
    """Reject any baseline other than the exact Base SHA approved for PR #73."""
    validate_sha(value)
    if value != EXPECTED_BASELINE_SHA:
        raise ValueError(
            f"Baseline SHA must equal the approved main Base {EXPECTED_BASELINE_SHA}; got {value}"
        )
    return value


def validate_candidate_identity(
    candidate_sha: str, expected_candidate_sha: str, checked_out_sha: str
) -> str:
    """Require CLI candidate, explicit dispatch SHA and checkout HEAD to be identical."""
    candidate = validate_sha(candidate_sha)
    expected = validate_sha(expected_candidate_sha)
    checked_out = validate_sha(checked_out_sha)
    if candidate != expected:
        raise ValueError(
            f"Candidate SHA differs from explicitly approved SHA: {candidate} != {expected}"
        )
    if checked_out != expected:
        raise ValueError(
            f"Checked-out HEAD differs from explicitly approved SHA: {checked_out} != {expected}"
        )
    return candidate


def resolve_mode_timeout_minutes(mode: str, requested_minutes: int | None = None) -> int:
    """Resolve a mode-specific timeout without allowing budgets below measured needs."""
    if mode not in MODE_TIMEOUT_MINUTES:
        raise ValueError(f"Unsupported experiment mode: {mode}")
    default_minutes = MODE_TIMEOUT_MINUTES[mode]
    if requested_minutes is None:
        return default_minutes
    if isinstance(requested_minutes, bool) or not isinstance(requested_minutes, int):
        raise ValueError("timeout minutes must be an integer")
    if requested_minutes < default_minutes:
        raise ValueError(
            f"{mode} timeout cannot be below its evidence-based budget of {default_minutes} minutes"
        )
    if requested_minutes > MAX_EXPERIMENT_TIMEOUT_MINUTES:
        raise ValueError(
            f"timeout minutes cannot exceed {MAX_EXPERIMENT_TIMEOUT_MINUTES}; "
            "the workflow reserves time for report and artifact upload"
        )
    return requested_minutes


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


def build_evidence_manifest(root: Path) -> dict[str, dict[str, object]]:
    """Hash every expected raw evidence file and mark absent files explicitly."""
    manifest: dict[str, dict[str, object]] = {}
    for relative in EVIDENCE_FILENAMES:
        path = root / relative
        if path.is_file():
            payload = path.read_bytes()
            manifest[relative] = {
                "present": True,
                "size_bytes": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
            }
        else:
            manifest[relative] = {
                "present": False,
                "size_bytes": None,
                "sha256": None,
            }
    return manifest

def write_final_evidence_manifest(root: Path, report_path: Path) -> Path:
    """Write a detached manifest that includes the final report's SHA-256.

    The report cannot contain its own digest without a self-referential hash.
    Keep raw-file hashes in the report and publish this detached final manifest.
    """
    if report_path.parent.resolve() != root.resolve() or report_path.name != "engine-ab-report.json":
        raise ValueError("Report must be engine-ab-report.json inside the evidence directory")
    manifest = build_evidence_manifest(root)
    if not report_path.is_file():
        raise FileNotFoundError(report_path)
    report_bytes = report_path.read_bytes()
    manifest[report_path.name] = {
        "present": True,
        "size_bytes": len(report_bytes),
        "sha256": hashlib.sha256(report_bytes).hexdigest(),
    }
    manifest_path = root / "evidence-manifest.json"
    manifest_path.write_text(
        json.dumps({"schema": 1, "files": manifest}, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest_path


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
        "-concurrency", "1", "-maxmoves", str(MAX_MOVES), "-sprt", f"elo0={elo0}", f"elo1={elo1}",
        f"alpha={alpha}", f"beta={beta}", "model=logistic",
        "-event", f"PyChess_AB_{label}", "-pgnout", f"file={output_dir / 'games.pgn'}",
        "notation=uci", "nodes=true", "nps=true", "pv=true", "timeleft=true", "append=false",
        "-events", f"file={output_dir / 'events.ndjson'}", "info=true", "interval=250",
        "-log", f"file={output_dir / 'fastchess.log'}", "level=info", "append=false"])
    return command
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
) -> str:
    """Strength inference requires valid matches, non-smoke sampling and engine decision changes."""
    if not measurement_valid:
        return "not_evaluable_invalid_measurement"
    if smoke_test or rounds < 20 or not decision_logic_changed:
        return "not_evaluable_smoke_or_no_engine_change"
    if set(experiments) != {"fixed_nodes", "fixed_time"}:
        return "inconclusive_or_unavailable"
    decisions = [experiments[mode].get("sprt", {}).get("decision", "unavailable")
                 for mode in ("fixed_nodes", "fixed_time")]
    if all(decision == "h1_accepted" for decision in decisions):
        return "candidate_h1_accepted_in_both_modes"
    if all(decision == "h0_accepted" for decision in decisions):
        return "h0_accepted_in_both_modes"
    if "h0_accepted" in decisions and "h1_accepted" in decisions:
        return "conflicting_sprt_decisions_between_modes"
    return "inconclusive_or_unavailable"


def summarize_mode_strength_status(
    mode: str,
    experiment: dict[str, object],
    measurement_valid: bool,
    *,
    smoke_test: bool,
    decision_logic_changed: bool,
    rounds: int,
) -> str:
    """Report one mode honestly; one mode alone cannot represent a two-mode decision."""
    if mode not in MODE_TIMEOUT_MINUTES:
        return "not_evaluable_invalid_mode"
    if not measurement_valid:
        return "not_evaluable_invalid_measurement"
    if smoke_test or rounds < 20 or not decision_logic_changed:
        return "not_evaluable_smoke_or_no_engine_change"
    decision = experiment.get("sprt", {}).get("decision", "unavailable")
    if decision == "h1_accepted":
        return f"candidate_h1_accepted_in_{mode}_only"
    if decision == "h0_accepted":
        return f"h0_accepted_in_{mode}_only"
    return f"inconclusive_or_unavailable_in_{mode}_only"


def is_mode_strength_eligible(
    experiment: dict[str, object],
    measurement_valid: bool,
    *,
    smoke_test: bool,
    decision_logic_changed: bool,
    rounds: int,
) -> bool:
    """A mode is reviewable only with valid full evidence and an actual SPRT boundary."""
    decision = experiment.get("sprt", {}).get("decision", "unavailable")
    return (
        measurement_valid
        and not smoke_test
        and rounds >= 20
        and decision_logic_changed
        and decision in ("h0_accepted", "h1_accepted")
    )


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

def validate_fastchess_result(
    output_dir: Path, *, returncode: int | None, stdout: str, stderr: str
) -> dict[str, object]:
    """Validate complete move-by-move agreement among NDJSON, PGN and legal chess state."""
    errors: list[str] = []
    observed_warnings = [
        line.strip()
        for source in (stdout, stderr)
        for line in source.splitlines()
        if re.search(r"\bwarning\b|^\s*WARN(?:\s|;|\])", line, re.IGNORECASE)
    ]
    log_path = output_dir / "fastchess.log"
    if log_path.is_file():
        observed_warnings.extend(
            line.strip()
            for line in log_path.read_text(encoding="utf-8", errors="replace").splitlines()
            if re.search(r"\[WARN\s*\]|\bwarning\b", line, re.IGNORECASE)
        )
    # This exact Fastchess warning only means no optional score line was
    # available for a move. WDL SPRT is based on completed game outcomes.
    # It is nonfatal only when all games, paired colors, PGN and NDJSON pass
    # the complete integrity checks below.
    nonfatal_warning_re = re.compile(
        r"Warning; No info line available to extract score from engine [A-Za-z0-9_.-]+$",
        re.IGNORECASE,
    )
    nonfatal_warnings = [line for line in observed_warnings if nonfatal_warning_re.search(line)]
    warnings = [line for line in observed_warnings if not nonfatal_warning_re.search(line)]
    if returncode != 0:
        errors.append(f"Fastchess exited with return code {returncode!r}")
    if warnings:
        errors.append(f"Fastchess emitted {len(warnings)} unrecognized warning(s)")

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
            event_type = event["event"]
            if event_type not in FASTCHESS_EVENT_TYPES:
                errors.append(
                    f"Unknown NDJSON event type {event_type!r} at line {line_number}"
                )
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
    aborted_ids = [
        event.get("game") for event in aborted
        if isinstance(event.get("game"), int) and not isinstance(event.get("game"), bool)
    ]
    aborted_game_ids = sorted(set(aborted_ids))
    if len(aborted_ids) != len(aborted):
        errors.append("Fastchess reported game_aborted event(s) with invalid game IDs")
    if len(aborted_ids) != len(aborted_game_ids):
        errors.append("Fastchess reported duplicate game_aborted IDs")
    if aborted:
        errors.append(f"Fastchess reported {len(aborted_game_ids)} aborted game(s) across {len(aborted)} abort event(s)")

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
    sprt = parse_sprt_summary(stdout)
    sprt["tournament_finish_reason"] = finish_reason
    expected_sprt_decision = {"sprt_h0": "h0_accepted", "sprt_h1": "h1_accepted"}.get(finish_reason)
    if expected_sprt_decision and sprt["decision"] != expected_sprt_decision:
        errors.append(
            f"Fastchess finish reason {finish_reason!r} conflicts with last SPRT summary {sprt['decision']!r}"
        )
    if finish_reason == "completed" and sprt["decision"] in ("h0_accepted", "h1_accepted"):
        errors.append(
            f"Last SPRT summary {sprt['decision']!r} conflicts with scheduled-completion reason"
        )
    if isinstance(total_games, int) and len(finishes) < total_games and finish_reason not in ("sprt_h0", "sprt_h1"):
        errors.append(
            f"Tournament stopped after {len(finishes)} of {total_games} scheduled games without a matching SPRT finish reason"
        )
    started_game_ids = set(starts_by_id)
    finished_game_ids = set(finishes_by_id)
    games_not_started = (
        max(0, total_games - len(started_game_ids))
        if isinstance(total_games, int) and not isinstance(total_games, bool) and total_games >= 0
        else None
    )
    return {
        "measurement_valid": not errors,
        "validation_status": "valid" if not errors else "invalid",
        "validation_errors": errors,
        "warning_count": len(observed_warnings),
        "nonfatal_warning_count": len(nonfatal_warnings),
        "games_started": len(started_game_ids),
        "games_finished": len(finished_game_ids),
        "games_incomplete": len(started_game_ids - finished_game_ids),
        "games_cancelled": len(aborted_game_ids),
        "cancelled_event_count": len(aborted),
        "cancelled_game_ids": aborted_game_ids,
        "games_not_started": games_not_started,
        "scheduled_games": total_games,
        "rounds_completed": len(rounds),
        "tournament_finish_reason": finish_reason,
        "game_results": {str(game_id): event.get("result") for game_id, event in finishes_by_id.items()},
        "game_terminations": {str(game_id): event.get("termination") for game_id, event in finishes_by_id.items()},
        "move_counts": {str(game_id): len(moves_by_game.get(game_id, [])) for game_id in starts_by_id},
        "sprt": sprt,
    }

def run_experiment(command: list[str], output_dir: Path, timeout_seconds: int) -> dict[str, object]:
    output_dir.mkdir(parents=True, exist_ok=True)
    for filename in ("games.pgn", "events.ndjson", "fastchess.log", "stdout.txt", "stderr.txt"):
        old_file = output_dir / filename
        if old_file.exists():
            old_file.unlink()
    started = time.monotonic()
    timed_out = False
    try:
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=timeout_seconds,
            env={**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1"}, check=False)
        stdout, stderr, returncode = result.stdout, result.stderr, result.returncode
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        stdout = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        returncode = None
    (output_dir / "stdout.txt").write_text(stdout, encoding="utf-8")
    (output_dir / "stderr.txt").write_text(stderr, encoding="utf-8")
    validation = validate_fastchess_result(output_dir, returncode=returncode, stdout=stdout, stderr=stderr)
    if timed_out:
        validation["validation_errors"].append(f"Fastchess exceeded {timeout_seconds}-second timeout")
        validation["measurement_valid"] = False
        validation["validation_status"] = "invalid"
    return {
        "returncode": returncode, "run_succeeded": returncode == 0 and not timed_out, "timed_out": timed_out,
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "stdout_file": "stdout.txt", "stderr_file": "stderr.txt",
        "pgn_file": "games.pgn" if (output_dir / "games.pgn").exists() else None,
        "events_file": "events.ndjson" if (output_dir / "events.ndjson").exists() else None,
        "log_file": "fastchess.log" if (output_dir / "fastchess.log").exists() else None,
        **validation,
    }

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", required=True, choices=("fixed_nodes", "fixed_time"))
    parser.add_argument("--baseline-sha", default=DEFAULT_BASELINE_SHA, help="Pinned full Base SHA")
    parser.add_argument("--candidate-sha", required=True, help="Full SHA of the candidate commit")
    parser.add_argument("--expected-candidate-sha", required=True, help="Full SHA supplied explicitly at workflow dispatch")
    parser.add_argument("--fastchess", required=True, type=Path, help="Path to the pinned Fastchess binary")
    parser.add_argument("--rounds", type=int, default=100, help="Maximum paired opening rounds")
    parser.add_argument("--nodes-per-move", type=int, default=10_000)
    parser.add_argument("--time-control", default="5+0.5")
    parser.add_argument("--hash-mb", type=int, default=32)
    parser.add_argument("--opening-seed", type=int, default=20261214)
    parser.add_argument("--elo0", type=float, default=0.0)
    parser.add_argument("--elo1", type=float, default=2.0)
    parser.add_argument("--alpha", type=float, default=0.05)
    parser.add_argument("--beta", type=float, default=0.05)
    parser.add_argument("--timeout-minutes", type=int, default=None, help="Cannot be shorter than the mode's evidence-based budget")
    parser.add_argument("--smoke-test", action="store_true", help="Mark this run as operational smoke only; never infer strength")
    parser.add_argument("--output-dir", type=Path, default=Path("artifacts/engine-ab"))
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        baseline_sha = resolve_commit(validate_baseline_sha(args.baseline_sha))
        candidate_sha = resolve_commit(args.candidate_sha)
        checked_out_sha = _run_git("rev-parse", "HEAD")
        expected_candidate_sha = validate_sha(args.expected_candidate_sha)
        validate_candidate_identity(candidate_sha, expected_candidate_sha, checked_out_sha)
        if baseline_sha == candidate_sha:
            raise ValueError("Baseline and candidate commits must be different")
        _run_git("merge-base", "--is-ancestor", baseline_sha, candidate_sha)
        timeout_minutes = resolve_mode_timeout_minutes(args.mode, args.timeout_minutes)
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
        if not (0 < args.alpha < 1 and 0 < args.beta < 1):
            raise ValueError("--alpha and --beta must be strictly between 0 and 1")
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
        "schema_version": 3,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "repository": _run_git("remote", "get-url", "origin"),
        "experiment_mode": args.mode,
        "baseline_sha": baseline_sha,
        "expected_baseline_sha": EXPECTED_BASELINE_SHA,
        "candidate_sha": candidate_sha,
        "expected_candidate_sha": expected_candidate_sha,
        "checked_out_sha": checked_out_sha,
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
            "mode": args.mode,
            "opening_count": len(opening_metadata),
            "opening_set_sha256": opening_sha256,
            "opening_seed": args.opening_seed,
            "opening_families": len(OPENINGS),
            "variants_per_family": OPENING_VARIANTS_PER_FAMILY,
            "engine_order": ["candidate", "baseline"],
            "rounds_per_experiment": args.rounds,
            "smoke_test": args.smoke_test,
            "minimum_rounds_for_strength_evaluation": 20,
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
            "timeout_minutes_for_this_mode": timeout_minutes,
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

                report["strength_source_sha256"]["baseline"] = _hash_files(baseline_worktree, STRENGTH_FILES)
                report["strength_source_sha256"]["candidate"] = _hash_files(candidate_worktree, STRENGTH_FILES)
                report["decision_logic_sha256"]["baseline"] = _hash_files(baseline_worktree, DECISION_FILES)
                report["decision_logic_sha256"]["candidate"] = _hash_files(candidate_worktree, DECISION_FILES)
                report["all_engine_source_sha256"]["baseline"] = _hash_files(baseline_worktree, ALL_ENGINE_FILES)
                report["all_engine_source_sha256"]["candidate"] = _hash_files(candidate_worktree, ALL_ENGINE_FILES)

                mode = args.mode
                experiment_dir = output_dir
                command = build_fastchess_command(
                    fastchess, sys.executable, baseline_worktree, candidate_worktree,
                    output_dir / "openings.epd", experiment_dir,
                    mode=mode, rounds=args.rounds, nodes_per_move=args.nodes_per_move,
                    time_control=args.time_control, hash_mb=args.hash_mb, elo0=args.elo0,
                    elo1=args.elo1, alpha=args.alpha, beta=args.beta, opening_seed=args.opening_seed,
                )
                result = run_experiment(command, experiment_dir, timeout_minutes * 60)
                result["command"] = command
                result["strength_source_changed"] = (
                    report["strength_source_sha256"]["baseline"] != report["strength_source_sha256"]["candidate"]
                )
                result["decision_logic_changed"] = (
                    report["decision_logic_sha256"]["baseline"] != report["decision_logic_sha256"]["candidate"]
                )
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
    mode_result = experiments.get(args.mode, {})
    measurement_valid = (
        set(experiments) == {args.mode}
        and bool(mode_result.get("measurement_valid"))
    )
    decision_logic_changed_flag = bool(decision_changed)
    mode_strength_eligible = is_mode_strength_eligible(
        mode_result,
        measurement_valid,
        smoke_test=args.smoke_test,
        decision_logic_changed=decision_logic_changed_flag,
        rounds=args.rounds,
    )
    mode_exclusion_reasons: list[str] = []
    if not measurement_valid:
        mode_exclusion_reasons.append("invalid_or_incomplete_match_evidence")
    if args.smoke_test:
        mode_exclusion_reasons.append("smoke_test_run")
    if args.rounds < 20:
        mode_exclusion_reasons.append("rounds_below_20")
    if not decision_logic_changed_flag:
        mode_exclusion_reasons.append("no_engine_decision_logic_files_changed")
    if mode_result.get("sprt", {}).get("decision") not in ("h0_accepted", "h1_accepted"):
        mode_exclusion_reasons.append("no_sprt_boundary_decision")
    report["measurement_status"] = "valid" if measurement_valid else "invalid"
    report["run_summary"] = {
        "mode": args.mode,
        "scheduled_games": mode_result.get("scheduled_games"),
        "games_started": mode_result.get("games_started"),
        "games_finished": mode_result.get("games_finished"),
        "games_incomplete": mode_result.get("games_incomplete"),
        "games_cancelled": mode_result.get("games_cancelled"),
        "games_not_started": mode_result.get("games_not_started"),
        "tournament_finish_reason": mode_result.get("tournament_finish_reason"),
    }
    report["mode_strength_eligible"] = mode_strength_eligible
    # A single-mode report can never satisfy the overall two-mode acceptance gate.
    report["strength_eligible"] = False
    report["strength_eligibility_reasons"] = mode_exclusion_reasons + [
        "both_fixed_nodes_and_fixed_time_modes_are_required_for_overall_acceptance"
    ]
    report["strength_status"] = summarize_mode_strength_status(
        args.mode, mode_result, measurement_valid,
        smoke_test=args.smoke_test,
        decision_logic_changed=decision_logic_changed_flag,
        rounds=args.rounds,
    )
    report["overall_strength_status"] = "pending_second_mode_and_manual_review"
    report["evidence_manifest"] = build_evidence_manifest(output_dir)
    report_path = output_dir / "engine-ab-report.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    manifest_path = write_final_evidence_manifest(output_dir, report_path)
    print(json.dumps({
        "experiment_mode": args.mode,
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
        "evidence_manifest": str(manifest_path),
    }, ensure_ascii=False, indent=2))
    return 2 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
