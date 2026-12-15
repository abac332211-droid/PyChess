#!/usr/bin/env python3
"""Paired-color match calibration for PyChess opponent difficulty profiles.

Measures the implemented engine policies, not human Elo. Each opening is played
twice with the player colors swapped. Each player owns an isolated EngineBridge
and UCI process so the opponents do not share transposition tables.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
import platform
import random
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from educational_arrows.server import EngineBridge, OPPONENT_PROFILES
from pychess_engine.constants import START_FEN
from pychess_engine.position import Position, uci_to_move


# Every opening is replayed through Position.legal_moves() before matches start.
# All lines begin from the standard initial position and are stored as UCI.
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


def validate_openings() -> None:
    for name, line in OPENINGS:
        position = Position(START_FEN, strict_fen=True)
        for ply, token in enumerate(line, start=1):
            move = uci_to_move(position, token)
            if move is None:
                raise ValueError(f"Invalid opening {name!r} at ply {ply}: {token}")
            position.make_move(move)


def _outcome_score_for_lower(position: Position, terminal: str, lower_is_white: bool) -> float:
    if terminal != "checkmate":
        return 0.5
    winner_is_white = position.turn == "b"
    return 1.0 if winner_is_white == lower_is_white else 0.0


def _terminal_status(position: Position) -> str | None:
    """Return an automatic/forced terminal status for the current position."""
    terminal = position.automatic_draw_status()
    if terminal is not None:
        return terminal
    if not position.legal_moves():
        return "checkmate" if position.in_check() else "stalemate"
    return None


def _game_record(
    position: Position,
    opening_name: str,
    lower_is_white: bool,
    terminal: str,
    history: list[str],
    move_counts: dict[str, int],
    elapsed: dict[str, float],
) -> dict:
    """Build an auditable result, preserving the full UCI line and final FEN."""
    final_fen = position.to_fen()
    fen_fields = final_fen.split()
    try:
        halfmove_clock = int(fen_fields[4])
        fullmove_number = int(fen_fields[5])
    except (IndexError, ValueError):
        halfmove_clock = None
        fullmove_number = None
    return {
        "opening": opening_name,
        "lower_is_white": lower_is_white,
        "score_lower": (
            None if terminal == "ply_cap_censored"
            else _outcome_score_for_lower(position, terminal, lower_is_white)
        ),
        "termination": terminal,
        "plies": len(history),
        "moves_by_player": dict(move_counts),
        "search_seconds_by_player": dict(elapsed),
        "move_history_uci": list(history),
        "final_fen": final_fen,
        "halfmove_clock": halfmove_clock,
        "fullmove_number": fullmove_number,
    }


def play_game(
    lower_level: int,
    higher_level: int,
    opening_name: str,
    opening_moves: tuple[str, ...],
    lower_is_white: bool,
    max_plies: int,
) -> dict:
    """Play one game; a still-live position at the exact cap is censored."""
    position = Position(START_FEN, strict_fen=True)
    history: list[str] = []
    for token in opening_moves:
        move = uci_to_move(position, token)
        if move is None:
            raise ValueError(f"Opening {opening_name!r} became illegal at {token}")
        position.make_move(move)
        history.append(token)

    lower_engine = EngineBridge()
    higher_engine = EngineBridge()
    move_counts = {"lower": 0, "higher": 0}
    elapsed = {"lower": 0.0, "higher": 0.0}
    try:
        while len(history) < max_plies:
            terminal = _terminal_status(position)
            if terminal is not None:
                return _game_record(
                    position, opening_name, lower_is_white, terminal,
                    history, move_counts, elapsed
                )

            is_white_to_move = position.turn == "w"
            is_lower_turn = is_white_to_move == lower_is_white
            player = "lower" if is_lower_turn else "higher"
            level = lower_level if is_lower_turn else higher_level
            bridge = lower_engine if is_lower_turn else higher_engine

            started = time.perf_counter()
            selected = bridge.best_move_for_level(
                position.to_fen(), level=level, history=history
            )
            elapsed[player] += time.perf_counter() - started
            if not selected:
                raise RuntimeError(
                    f"Level {level} returned no move in non-terminal position "
                    f"{position.to_fen()}"
                )
            move = uci_to_move(position, selected)
            if move is None:
                raise RuntimeError(
                    f"Level {level} returned illegal move {selected!r} "
                    f"in {position.to_fen()}"
                )
            position.make_move(move)
            history.append(selected)
            move_counts[player] += 1

        # The last move may itself have delivered mate or an automatic draw.
        # Re-check at the boundary before classifying the game as censored.
        terminal = _terminal_status(position)
        if terminal is not None:
            return _game_record(
                position, opening_name, lower_is_white, terminal,
                history, move_counts, elapsed
            )
        return _game_record(
            position, opening_name, lower_is_white, "ply_cap_censored",
            history, move_counts, elapsed
        )
    finally:
        lower_engine.close()
        higher_engine.close()

def _quantile(sorted_values: list[float], probability: float) -> float:
    if not sorted_values:
        raise ValueError("quantile requires at least one value")
    position = (len(sorted_values) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return sorted_values[lower]
    fraction = position - lower
    return sorted_values[lower] * (1.0 - fraction) + sorted_values[upper] * fraction


def bootstrap_mean_interval(
    values: list[float], seed: int, resamples: int = 10000
) -> tuple[float, float]:
    """Percentile bootstrap over paired-opening clusters, never individual games."""
    if len(values) < 2:
        raise ValueError("At least two completed opening pairs are required")
    rng = random.Random(seed)
    count = len(values)
    means = [
        sum(values[rng.randrange(count)] for _ in range(count)) / count
        for _ in range(resamples)
    ]
    means.sort()
    return _quantile(means, 0.025), _quantile(means, 0.975)


def elo_from_score(score: float) -> float | None:
    """Convert score to Elo difference; boundary scores have no finite estimate."""
    if not 0.0 < score < 1.0:
        return None
    return 400.0 * math.log10(score / (1.0 - score))


def summarize_pairs(pair_results: list[dict], seed: int, min_pairs: int = 20) -> dict:
    complete = [
        item for item in pair_results
        if len(item.get("games", [])) == 2
        and all(game.get("score_lower") is not None for game in item["games"])
    ]
    incomplete = len(pair_results) - len(complete)
    if incomplete or len(complete) < 2:
        return {
            "complete_opening_pairs": len(complete),
            "incomplete_opening_pairs": incomplete,
            "higher_level_score": None,
            "score_95_ci": None,
            "elo_difference": None,
            "elo_95_ci": None,
            "verdict": "INCOMPLETE",
        }

    # Each independent observation is a pair of games with colors swapped.
    cluster_scores = [
        sum(1.0 - game["score_lower"] for game in item["games"]) / 2.0
        for item in complete
    ]
    mean_score = sum(cluster_scores) / len(cluster_scores)
    low, high = bootstrap_mean_interval(cluster_scores, seed=seed)
    elo = elo_from_score(mean_score)
    elo_low = elo_from_score(low)
    elo_high = elo_from_score(high)

    if len(complete) < min_pairs:
        verdict = "INSUFFICIENT_SAMPLE"
    elif low > 0.5:
        verdict = "EVIDENCE_HIGHER_LEVEL_STRONGER"
    elif high < 0.5:
        verdict = "EVIDENCE_ORDERING_REVERSED"
    else:
        verdict = "INCONCLUSIVE"

    return {
        "complete_opening_pairs": len(complete),
        "incomplete_opening_pairs": incomplete,
        "higher_level_score": mean_score,
        "score_95_ci": [low, high],
        "elo_difference": elo,
        "elo_95_ci": [elo_low, elo_high],
        "verdict": verdict,
        "interpretation": (
            "The Elo figure is a sample estimate against the adjacent configured "
            "policy, not a human rating and not a certification."
        ),
    }


def _git_head() -> str | None:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def run_calibration(
    lower_level: int,
    higher_level: int,
    pairs: int,
    seed: int,
    max_plies: int,
) -> dict:
    if higher_level != lower_level + 1:
        raise ValueError("Only adjacent levels may be compared (for example 2-3)")
    if lower_level not in OPPONENT_PROFILES or higher_level not in OPPONENT_PROFILES:
        raise ValueError("Levels must be in the range 1..5")
    if not 2 <= pairs <= len(OPENINGS):
        raise ValueError(f"pairs must be between 2 and {len(OPENINGS)}")
    if not 1 <= max_plies <= 500 or max_plies <= max(len(line) for _, line in OPENINGS):
        raise ValueError("max_plies must be between the longest opening and 500")
    validate_openings()

    ordered_openings = list(OPENINGS)
    random.Random(seed).shuffle(ordered_openings)
    selected_openings = ordered_openings[:pairs]
    results = []
    for index, (name, moves) in enumerate(selected_openings, start=1):
        print(
            f"[{index}/{pairs}] {name}: levels {lower_level} vs {higher_level}; "
            "lower plays White first, then colors reverse",
            flush=True,
        )
        first = play_game(lower_level, higher_level, name, moves, True, max_plies)
        print(
            f"  game 1: {first['termination']}, score(lower)={first['score_lower']}, "
            f"plies={first['plies']}",
            flush=True,
        )
        second = play_game(lower_level, higher_level, name, moves, False, max_plies)
        print(
            f"  game 2: {second['termination']}, score(lower)={second['score_lower']}, "
            f"plies={second['plies']}",
            flush=True,
        )
        results.append({"opening": name, "games": [first, second]})

    summary = summarize_pairs(results, seed=seed + lower_level * 100 + higher_level)
    payload = {
        "schema_version": 1,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "repository_commit": os.environ.get("GITHUB_SHA") or _git_head(),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "machine": platform.machine(),
            "processor": platform.processor(),
        },
        "protocol": {
            "method": "paired_openings_color_swapped",
            "time_control": "depth_limited_profiles",
            "engine_hash_mb": 32,
            "engine_threads": 1,
            "own_book": False,
            "max_total_plies": max_plies,
            "bootstrap_resamples": 10000,
            "bootstrap_unit": "two-game color-swapped opening pair",
        },
        "levels": {
            "lower": {"level": lower_level, **OPPONENT_PROFILES[lower_level]},
            "higher": {"level": higher_level, **OPPONENT_PROFILES[higher_level]},
        },
        "seed": seed,
        "opening_names": [name for name, _ in selected_openings],
        "opening_set_sha256": hashlib.sha256(
            json.dumps(selected_openings, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest(),
        "pair_results": results,
        "summary": summary,
    }
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair", required=True, choices=("1-2", "2-3", "3-4", "4-5"))
    parser.add_argument("--pairs", type=int, default=20, help="Unique opening pairs (2..20)")
    parser.add_argument("--seed", type=int, default=20261209)
    parser.add_argument("--max-plies", type=int, default=300)
    parser.add_argument("--output", type=Path, default=Path("artifacts/opponent-calibration.json"))
    args = parser.parse_args()
    lower, higher = (int(value) for value in args.pair.split("-"))

    try:
        report = run_calibration(lower, higher, args.pairs, args.seed, args.max_plies)
    except (ValueError, RuntimeError, TimeoutError) as exc:
        print(f"Calibration failed closed: {exc}", file=sys.stderr)
        return 2

    args.output.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    args.output.write_text(encoded, encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2), flush=True)
    print(f"Report: {args.output}", flush=True)
    if report["summary"]["verdict"] == "INCOMPLETE":
        return 2
    # INSUFFICIENT_SAMPLE is successful harness execution, never a calibration pass.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
