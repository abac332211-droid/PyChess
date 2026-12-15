import unittest
from unittest.mock import patch

from pychess_engine.constants import START_FEN
from pychess_engine.position import Position, uci_to_move
from tools.benchmark_opponent_strength import (
    OPENINGS,
    bootstrap_mean_interval,
    elo_from_score,
    summarize_pairs,
    validate_openings,
    play_game,
)


class OpponentCalibrationTests(unittest.TestCase):
    def test_all_paired_opening_lines_are_legal_from_start_position(self):
        validate_openings()
        self.assertEqual(len(OPENINGS), 20)
        for name, line in OPENINGS:
            position = Position(START_FEN, strict_fen=True)
            for token in line:
                move = uci_to_move(position, token)
                self.assertIsNotNone(move, (name, token, position.to_fen()))
                position.make_move(move)

    def test_bootstrap_interval_is_reproducible_and_ordered(self):
        values = [0.5, 0.75, 1.0, 0.25, 0.75, 0.5]
        first = bootstrap_mean_interval(values, seed=1234, resamples=2000)
        second = bootstrap_mean_interval(values, seed=1234, resamples=2000)
        self.assertEqual(first, second)
        self.assertLessEqual(first[0], first[1])

    def test_score_to_elo_handles_extreme_scores_without_infinity(self):
        self.assertIsNone(elo_from_score(0.0))
        self.assertIsNone(elo_from_score(1.0))
        self.assertAlmostEqual(elo_from_score(0.5), 0.0)
        self.assertGreater(elo_from_score(0.75), 0.0)
        self.assertLess(elo_from_score(0.25), 0.0)

    def test_color_swapped_pair_is_the_statistical_unit(self):
        pairs = [
            {"games": [{"score_lower": 0.0}, {"score_lower": 0.0}]},
            {"games": [{"score_lower": 0.0}, {"score_lower": 0.5}]},
            {"games": [{"score_lower": 0.5}, {"score_lower": 0.0}]},
        ]
        result = summarize_pairs(pairs, seed=7, min_pairs=2)
        self.assertEqual(result["complete_opening_pairs"], 3)
        self.assertEqual(result["incomplete_opening_pairs"], 0)
        self.assertAlmostEqual(result["higher_level_score"], 5.0 / 6.0)
        self.assertIn(result["verdict"], {
            "EVIDENCE_HIGHER_LEVEL_STRONGER",
            "INCONCLUSIVE",
            "INSUFFICIENT_SAMPLE",
        })

    def test_incomplete_color_swap_pair_disables_strength_conclusion(self):
        pairs = [
            {"games": [{"score_lower": 0.0}, {"score_lower": None}]},
            {"games": [{"score_lower": 0.0}, {"score_lower": 0.0}]},
        ]
        result = summarize_pairs(pairs, seed=8, min_pairs=1)
        self.assertEqual(result["verdict"], "INCOMPLETE")
        self.assertIsNone(result["score_95_ci"])
        self.assertEqual(result["incomplete_opening_pairs"], 1)

    def test_small_samples_cannot_be_reported_as_calibrated(self):
        pairs = [
            {"games": [{"score_lower": 0.0}, {"score_lower": 0.0}]},
            {"games": [{"score_lower": 0.0}, {"score_lower": 0.0}]},
        ]
        result = summarize_pairs(pairs, seed=9, min_pairs=20)
        self.assertEqual(result["verdict"], "INSUFFICIENT_SAMPLE")


    def test_terminal_state_after_exact_ply_cap_is_not_censored(self):
        class FakePosition:
            def __init__(self, *_args, **_kwargs):
                self.move_count = 0
                self.turn = "w"

            def automatic_draw_status(self):
                return None

            def legal_moves(self):
                return [object()] if self.move_count == 0 else []

            def in_check(self):
                return True

            def to_fen(self):
                return "7k/6Q1/6K1/8/8/8/8/8 b - - 1 1"

            def make_move(self, _move):
                self.move_count += 1
                self.turn = "b"

        class FakeEngine:
            def best_move_for_level(self, *_args, **_kwargs):
                return "e2e4"

            def close(self):
                pass

        with (
            patch("tools.benchmark_opponent_strength.Position", FakePosition),
            patch("tools.benchmark_opponent_strength.EngineBridge", FakeEngine),
            patch("tools.benchmark_opponent_strength.uci_to_move", return_value=object()),
        ):
            result = play_game(
                lower_level=3,
                higher_level=4,
                opening_name="boundary-test",
                opening_moves=(),
                lower_is_white=True,
                max_plies=1,
            )

        self.assertEqual(result["termination"], "checkmate")
        self.assertEqual(result["score_lower"], 1.0)
        self.assertEqual(result["plies"], 1)
        self.assertEqual(result["move_history_uci"], ["e2e4"])
        self.assertEqual(result["final_fen"], "7k/6Q1/6K1/8/8/8/8/8 b - - 1 1")
        self.assertEqual(result["halfmove_clock"], 1)
        self.assertEqual(result["fullmove_number"], 1)



if __name__ == "__main__":
    unittest.main()
