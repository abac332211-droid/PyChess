import unittest

from pychess_engine.constants import START_FEN
from pychess_engine.position import Position, uci_to_move
from tools.benchmark_opponent_strength import (
    OPENINGS,
    bootstrap_mean_interval,
    elo_from_score,
    summarize_pairs,
    validate_openings,
    _termination_status,
    _game_record,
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

    def test_terminal_rules_are_checked_before_the_ply_cap(self):
        # Checkmate has precedence over the 75-move automatic draw rule.
        mate_at_cap = Position("6rk/5Npp/8/8/8/8/8/6K1 b - - 150 60")
        self.assertEqual(_termination_status(mate_at_cap, 300, 300), "checkmate")

        draw_at_cap = Position("4k3/8/8/8/8/8/3R4/4K3 w - - 150 80")
        self.assertEqual(_termination_status(draw_at_cap, 300, 300), "seventyfive_moves")

    def test_nonterminal_position_at_ply_cap_is_censored_and_auditable(self):
        position = Position(START_FEN, strict_fen=True)
        moves = ("e2e4", "e7e5", "g1f3", "b8c6", "f1b5")
        for token in moves:
            move = uci_to_move(position, token)
            self.assertIsNotNone(move, token)
            position.make_move(move)

        self.assertEqual(_termination_status(position, len(moves), len(moves)), "ply_cap_censored")
        record = _game_record(
            position, list(moves), "test-opening", True,
            "ply_cap_censored", {"lower": 3, "higher": 2},
            {"lower": 1.25, "higher": 1.5},
        )
        self.assertIsNone(record["score_lower"])
        self.assertEqual(record["plies"], len(moves))
        self.assertEqual(record["final_fen"], position.to_fen())
        self.assertEqual(record["final_halfmove_clock"], position.halfmove)
        self.assertEqual(record["final_repetition_count"], position.repetition_count())
        self.assertEqual(record["moves_uci"], list(moves))
        self.assertIsInstance(record["claimable_draws_at_end"], list)

    def test_small_samples_cannot_be_reported_as_calibrated(self):
        pairs = [
            {"games": [{"score_lower": 0.0}, {"score_lower": 0.0}]},
            {"games": [{"score_lower": 0.0}, {"score_lower": 0.0}]},
        ]
        result = summarize_pairs(pairs, seed=9, min_pairs=20)
        self.assertEqual(result["verdict"], "INSUFFICIENT_SAMPLE")


if __name__ == "__main__":
    unittest.main()
