#!/usr/bin/env python3
"""Exploratory and independent-confirmation calibration for opponent profiles.

This tool changes profiles only in its own process. It never edits production
profile constants or source files. Exploration uses the original 20 openings;
confirmation uses a separate, predeclared 20-opening holdout set.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from educational_arrows.server import OPPONENT_PROFILES
from pychess_engine.constants import START_FEN
from pychess_engine.position import Position, uci_to_move
from tools.benchmark_opponent_strength import OPENINGS, run_calibration, validate_openings


CONFIRMATION_OPENINGS = (
    ("catalan-holdout", ("d2d4", "g8f6", "c2c4", "e7e6", "g2g3", "d7d5", "f1g2", "f8e7", "g1f3", "e8g8")),
    ("grunfeld-holdout", ("d2d4", "g8f6", "c2c4", "g7g6", "b1c3", "d7d5", "c4d5", "f6d5", "e2e4", "d5c3")),
    ("benoni-holdout", ("d2d4", "g8f6", "c2c4", "c7c5", "d4d5", "e7e6", "b1c3", "e6d5", "c4d5", "d7d6")),
    ("kings-gambit-holdout", ("e2e4", "e7e5", "f2f4", "e5f4", "g1f3", "g7g5", "h2h4", "g5g4", "f3e5")),
    ("evans-gambit-holdout", ("e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "f8c5", "b2b4", "c5b4", "c2c3", "b4a5")),
    ("spanish-exchange-holdout", ("e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6", "b5c6", "d7c6", "e1g1")),
    ("sicilian-taimanov-holdout", ("e2e4", "c7c5", "g1f3", "e7e6", "d2d4", "c5d4", "f3d4", "b8c6", "b1c3", "d8c7")),
    ("sicilian-dragon-holdout", ("e2e4", "c7c5", "g1f3", "d7d6", "d2d4", "c5d4", "f3d4", "g8f6", "b1c3", "g7g6")),
    ("alekhine-holdout", ("e2e4", "g8f6", "e4e5", "f6d5", "d2d4", "d7d6", "c2c4", "d5b6", "f2f4")),
    ("modern-defense-holdout", ("e2e4", "g7g6", "d2d4", "f8g7", "b1c3", "d7d6", "c1e3", "a7a6", "d1d2", "b7b5")),
    ("owen-defense-holdout", ("e2e4", "b7b6", "d2d4", "c8b7", "b1c3", "e7e6", "f1d3", "c7c5", "g1f3")),
    ("trompowsky-holdout", ("d2d4", "g8f6", "c1g5", "f6e4", "g5h4", "c7c5", "f2f3", "d8a5", "c2c3", "e4f6")),
    ("colle-holdout", ("d2d4", "d7d5", "g1f3", "g8f6", "e2e3", "e7e6", "f1d3", "c7c5", "b2b3")),
    ("stonewall-holdout", ("d2d4", "d7d5", "c2c4", "e7e6", "b1c3", "c7c6", "g1f3", "f7f5")),
    ("tarrasch-holdout", ("d2d4", "d7d5", "c2c4", "e7e6", "b1c3", "c7c5", "c4d5", "e6d5")),
    ("birds-holdout", ("f2f4", "d7d5", "g1f3", "g7g6", "e2e3", "f8g7", "f1e2", "g8f6", "e1g1")),
    ("reti-holdout", ("g1f3", "d7d5", "c2c4", "e7e6", "g2g3", "g8f6", "f1g2", "f8e7", "e1g1")),
    ("budapest-holdout", ("d2d4", "g8f6", "c2c4", "e7e5", "d4e5", "f6g4", "g1f3", "b8c6")),
    ("ponziani-holdout", ("e2e4", "e7e5", "g1f3", "b8c6", "c2c3", "g8f6", "d2d4", "f6e4", "d4d5")),
    ("center-game-holdout", ("e2e4", "e7e5", "d2d4", "e5d4", "d1d4", "b8c6", "d4e3", "g8f6", "b1c3")),
)


FINAL_CONFIRMATION_OPENINGS = (
    ("vienna-falkbeer-final", ("e2e4", "e7e5", "b1c3", "b8c6", "f2f4", "f8c5", "g1f3", "d7d6", "d2d3")),
    ("bishop-opening-final", ("e2e4", "e7e5", "f1c4", "g8f6", "d2d3", "b8c6", "g1f3", "f8c5")),
    ("ruy-lopez-early-d3-final", ("e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "g8f6", "d2d3", "f8c5")),
    ("italian-pianissimo-final", ("e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "f8c5", "d2d3", "d7d6", "c2c3")),
    ("two-knights-defence-final", ("e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "g8f6", "d2d3", "f8e7")),
    ("scotch-four-knights-final", ("e2e4", "e7e5", "g1f3", "b8c6", "d2d4", "e5d4", "f3d4", "f8c5", "c1e3")),
    ("kings-gambit-accepted-final", ("e2e4", "e7e5", "f2f4", "e5f4", "g1f3", "g7g5", "f1c4", "g5g4", "d2d4")),
    ("queens-gambit-accepted-final", ("d2d4", "d7d5", "c2c4", "d5c4", "e2e3", "g8f6", "f1c4", "e7e6")),
    ("queens-gambit-exchange-final", ("d2d4", "d7d5", "c2c4", "e7e6", "b1c3", "g8f6", "c4d5", "e6d5")),
    ("catalan-closed-final", ("d2d4", "g8f6", "c2c4", "e7e6", "g2g3", "d7d5", "f1g2", "c7c6")),
    ("grunfeld-exchange-final", ("d2d4", "g8f6", "c2c4", "g7g6", "b1c3", "d7d5", "c1f4", "f8g7", "e2e3", "e8g8", "g1f3", "c7c5")),
    ("benko-gambit-final", ("d2d4", "g8f6", "c2c4", "c7c5", "d4d5", "b7b5", "c4b5", "a7a6", "b5a6")),
    ("nimzo-indian-classical-final", ("d2d4", "g8f6", "c2c4", "e7e6", "b1c3", "f8b4", "d1c2", "e8g8", "a2a3", "b4c3", "c2c3")),
    ("bogo-indian-final", ("d2d4", "g8f6", "c2c4", "e7e6", "g1f3", "f8b4", "c1d2", "d8e7")),
    ("dutch-leningrad-final", ("d2d4", "f7f5", "g2g3", "g8f6", "f1g2", "g7g6", "g1f3", "f8g7", "e1g1")),
    ("english-symmetrical-final", ("c2c4", "c7c5", "b1c3", "b8c6", "g2g3", "g7g6", "f1g2", "f8g7")),
    ("pirc-austrian-final", ("e2e4", "d7d6", "d2d4", "g8f6", "b1c3", "g7g6", "f2f4", "f8g7", "g1f3")),
    ("alekhine-modern-final", ("e2e4", "g8f6", "e4e5", "f6d5", "d2d4", "d7d6", "g1f3", "c8g4")),
    ("reti-king-indian-final", ("g1f3", "d7d5", "g2g3", "g8f6", "f1g2", "e7e6", "e1g1", "f8e7")),
    ("albin-countergambit-final", ("d2d4", "d7d5", "c2c4", "e7e5", "d4e5", "d5d4")),
)

ALLOWED_PROFILE_FIELDS = {"depth", "multipv", "max_loss_cp", "mate_slack"}
EXPECTED_PAIR_BY_STAGE = {
    "explore-l2": "2-3",
    "explore-l1": "1-2",
    "explore-l5": "4-5",
}


def _parse_overrides(raw: str) -> dict[int, dict]:
    try:
        decoded = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid --overrides-json: {exc}") from exc
    if not isinstance(decoded, dict):
        raise ValueError("Profile overrides must be a JSON object keyed by level")
    result = {}
    for raw_level, values in decoded.items():
        if not isinstance(raw_level, str) or not raw_level.isdigit():
            raise ValueError("Profile override keys must be levels 1..5 as strings")
        level = int(raw_level)
        if level not in OPPONENT_PROFILES or not isinstance(values, dict) or not values:
            raise ValueError(f"Invalid override for opponent level {raw_level}")
        unknown = set(values) - ALLOWED_PROFILE_FIELDS
        if unknown:
            raise ValueError(f"Unsupported profile fields for level {level}: {sorted(unknown)}")
        normalized = {}
        for key, value in values.items():
            if type(value) is not int:
                raise ValueError(f"{key} for level {level} must be an integer")
            if key in ("depth", "multipv") and not 1 <= value <= 8:
                raise ValueError(f"{key} for level {level} must be between 1 and 8")
            if key == "max_loss_cp" and not 0 <= value <= 1000:
                raise ValueError("max_loss_cp must be between 0 and 1000")
            if key == "mate_slack" and not 0 <= value <= 10:
                raise ValueError("mate_slack must be between 0 and 10")
            normalized[key] = value
        result[level] = normalized
    return result


def _validate_stage_overrides(stage: str, overrides: dict[int, dict]) -> None:
    """Fail closed unless each stage has the exact intended frozen references."""
    if stage == "explore-l2":
        if set(overrides) != {2}:
            raise ValueError("Level-2 exploration may override level 2 only")
    elif stage == "explore-l1":
        if set(overrides) != {1, 2}:
            raise ValueError("Level-1 exploration must override level 1 and freeze level 2")
        if set(overrides[2]) != ALLOWED_PROFILE_FIELDS:
            raise ValueError("Level-2 reference must include its complete frozen profile")
    elif stage == "explore-l5":
        if set(overrides) != {5}:
            raise ValueError("Level-5 exploration may override level 5 only; level 4 stays frozen")
    elif stage in ("confirm", "confirm-final"):
        if set(overrides) != {1, 2, 3, 4, 5}:
            raise ValueError("Confirmation overrides must snapshot all five final profiles")
        for level in range(1, 6):
            if set(overrides[level]) != ALLOWED_PROFILE_FIELDS:
                raise ValueError(f"Confirmation must specify all four fields for level {level}")
    else:
        raise ValueError(f"Unknown stage: {stage}")


def _opening_final_positions(openings):
    """Return exact final FENs so holdouts cannot reuse a position via another move order."""
    fingerprints = set()
    for name, line in openings:
        position = Position(START_FEN, strict_fen=True)
        for token in line:
            move = uci_to_move(position, token)
            if move is None:
                raise ValueError(
                    f"Invalid opening {name!r} while computing final-position fingerprints: {token}"
                )
            position.make_move(move)
        # FEN's first four fields define the board/side/rights/EP state;
        # move counters must not make a reused position look independent.
        fingerprints.add(" ".join(position.to_fen().split()[:4]))
    return fingerprints


def run_experiment(
    stage: str,
    candidate_id: str,
    pair: str | None,
    overrides: dict[int, dict],
    pairs: int,
    seed: int,
    output: Path,
) -> list[dict]:
    if stage not in (*EXPECTED_PAIR_BY_STAGE, "confirm", "confirm-final"):
        raise ValueError(f"Unknown stage: {stage}")
    _validate_stage_overrides(stage, overrides)
    if stage in ("confirm", "confirm-final"):
        opening_set = (
            CONFIRMATION_OPENINGS if stage == "confirm"
            else FINAL_CONFIRMATION_OPENINGS
        )
        if pairs != len(opening_set):
            raise ValueError(
                f"{stage} requires all {len(opening_set)} holdout pairs"
            )
        if set(overrides) != {1, 2, 3, 4, 5}:
            raise ValueError("Confirmation overrides must snapshot all five final profiles")
        for level in range(1, 6):
            if set(overrides[level]) != ALLOWED_PROFILE_FIELDS:
                raise ValueError(f"Confirmation must specify all four fields for level {level}")
        pairs_to_run = ("1-2", "2-3", "3-4", "4-5") if pair is None else (pair,)
        opening_set_id = (
            "independent-confirmation-holdout-v1" if stage == "confirm"
            else "final-independent-confirmation-holdout-v2"
        )
    else:
        expected_pair = EXPECTED_PAIR_BY_STAGE[stage]
        if pair != expected_pair:
            raise ValueError(f"{stage} must compare pair {expected_pair}")
        if not 2 <= pairs <= len(OPENINGS):
            raise ValueError("Exploration pairs must be between 2 and 20")
        opening_set = OPENINGS
        opening_set_id = "exploration-legacy-openings-v1"
        pairs_to_run = (expected_pair,)

    validate_openings(OPENINGS)
    validate_openings(CONFIRMATION_OPENINGS)
    validate_openings(FINAL_CONFIRMATION_OPENINGS)
    datasets = (
        ("exploration", OPENINGS),
        ("first confirmation", CONFIRMATION_OPENINGS),
        ("final confirmation", FINAL_CONFIRMATION_OPENINGS),
    )
    for index, (left_name, left_data) in enumerate(datasets):
        left_names = {name for name, _ in left_data}
        left_lines = {line for _, line in left_data}
        for right_name, right_data in datasets[index + 1:]:
            right_names = {name for name, _ in right_data}
            right_lines = {line for _, line in right_data}
            if left_names & right_names:
                raise ValueError(
                    f"{left_name} and {right_name} opening names overlap"
                )
            if left_lines & right_lines:
                raise ValueError(
                    f"{left_name} and {right_name} reuse an identical UCI opening line"
                )
            if _opening_final_positions(left_data) & _opening_final_positions(right_data):
                raise ValueError(
                    f"{left_name} and {right_name} reach an identical final FEN"
                )

    original = deepcopy(OPPONENT_PROFILES)
    try:
        for level, values in overrides.items():
            OPPONENT_PROFILES[level].update(values)
        reports = []
        for pair_text in pairs_to_run:
            lower, higher = (int(part) for part in pair_text.split("-"))
            pair_output = (
                output.parent / f"{output.stem}-{pair_text}{output.suffix}"
                if stage in ("confirm", "confirm-final") and pair is None else output
            )
            experiment = {
                "stage": stage,
                "candidate_id": candidate_id,
                "profile_overrides": {
                    str(level): dict(values) for level, values in sorted(overrides.items())
                },
                "opening_set_id": opening_set_id,
                "opening_set_sha256": hashlib.sha256(
                    json.dumps(opening_set, ensure_ascii=False, sort_keys=True).encode("utf-8")
                ).hexdigest(),
            }
            report = run_calibration(
                lower, higher, pairs, seed, None,
                checkpoint_path=pair_output,
                opening_set=opening_set,
                experiment=experiment,
            )
            reports.append(report)
        return reports
    finally:
        for level in OPPONENT_PROFILES:
            OPPONENT_PROFILES[level].clear()
            OPPONENT_PROFILES[level].update(original[level])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", required=True, choices=(
        "explore-l2", "explore-l1", "explore-l5", "confirm", "confirm-final",
    ))
    parser.add_argument("--candidate-id", default="manual-candidate")
    parser.add_argument("--pair", choices=("1-2", "2-3", "3-4", "4-5"))
    parser.add_argument("--overrides-json", required=True)
    parser.add_argument("--pairs", type=int, default=8)
    parser.add_argument("--seed", type=int, default=20261216)
    parser.add_argument("--output", type=Path, default=Path("artifacts/opponent-tuning.json"))
    args = parser.parse_args()
    try:
        overrides = _parse_overrides(args.overrides_json)
        reports = run_experiment(
            args.stage, args.candidate_id, args.pair, overrides,
            args.pairs, args.seed, args.output,
        )
    except (ValueError, RuntimeError, TimeoutError) as exc:
        print(f"Tuning experiment failed closed: {exc}", file=sys.stderr)
        return 2

    for report in reports:
        print(json.dumps(report["summary"], ensure_ascii=False, indent=2), flush=True)
    return 0 if all(report["summary"]["verdict"] != "INCOMPLETE" for report in reports) else 2


if __name__ == "__main__":
    raise SystemExit(main())
