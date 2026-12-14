import unittest

from educational_arrows.server import (
    DEFAULT_OPPONENT_LEVEL, OPPONENT_PROFILES,
    _within_opponent_skill_window, parse_opponent_level, select_opponent_move,
)
from pychess_engine.position import Position


class TestOpponentLevels(unittest.TestCase):
    def test_default_play_depth_is_not_raised(self):
        self.assertEqual(DEFAULT_OPPONENT_LEVEL, 3)
        self.assertEqual(OPPONENT_PROFILES[3]["depth"], 3)
        self.assertEqual([OPPONENT_PROFILES[i]["depth"] for i in range(1, 6)], [2, 3, 3, 4, 5])

    def test_profiles_have_bounded_multi_pv_and_loss_windows(self):
        self.assertEqual([OPPONENT_PROFILES[i]["multipv"] for i in range(1, 6)], [5, 4, 1, 2, 1])
        # Level 3 preserves the legacy depth-3, single-PV search; it has no alternative line to weaken toward.
        self.assertEqual([OPPONENT_PROFILES[i]["max_loss_cp"] for i in range(1, 6)], [300, 160, 0, 30, 0])

    def test_level_parser_rejects_booleans_and_out_of_range_values(self):
        self.assertEqual(parse_opponent_level({}), 3)
        self.assertEqual(parse_opponent_level({"opponentLevel": "5"}), 5)
        for value in (True, False, 0, 6, 2.5, None, "2x"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    parse_opponent_level({"opponentLevel": value})

    def test_cp_window_is_bounded_and_does_not_mix_mate(self):
        profile = OPPONENT_PROFILES[1]
        self.assertTrue(_within_opponent_skill_window(
            {"kind": "cp", "value": 80}, {"kind": "cp", "value": -220}, profile
        ))
        self.assertFalse(_within_opponent_skill_window(
            {"kind": "cp", "value": 80}, {"kind": "cp", "value": -221}, profile
        ))
        self.assertFalse(_within_opponent_skill_window(
            {"kind": "cp", "value": 80}, {"kind": "mate", "value": -3}, profile
        ))
        self.assertFalse(_within_opponent_skill_window(
            {"kind": "mate", "value": 0}, {"kind": "mate", "value": 1}, profile
        ))

    def test_mate_window_preserves_direction_and_bounded_distance(self):
        profile = OPPONENT_PROFILES[1]
        self.assertTrue(_within_opponent_skill_window(
            {"kind": "mate", "value": 2}, {"kind": "mate", "value": 6}, profile
        ))
        self.assertFalse(_within_opponent_skill_window(
            {"kind": "mate", "value": 2}, {"kind": "mate", "value": 7}, profile
        ))
        self.assertTrue(_within_opponent_skill_window(
            {"kind": "mate", "value": -6}, {"kind": "mate", "value": -2}, profile
        ))
        self.assertFalse(_within_opponent_skill_window(
            {"kind": "mate", "value": -6}, {"kind": "mate", "value": -1}, profile
        ))

    def test_complete_legal_multi_pv_is_deterministic(self):
        position = Position()
        infos = {
            1: {"depth": 2, "multipv": 1, "score": {"kind": "cp", "value": 80}, "pv": ["e2e4"]},
            2: {"depth": 2, "multipv": 2, "score": {"kind": "cp", "value": -50}, "pv": ["d2d4"]},
        }
        args = dict(history=[], expected_multipv=2, expected_depth=2, bestmove="e2e4")
        first = select_opponent_move(position, infos, 1, **args)
        second = select_opponent_move(position, infos, 1, **args)
        self.assertEqual(first, second)
        self.assertIn(first, {"e2e4", "d2d4"})

    def test_incomplete_or_illegal_multi_pv_fails_closed(self):
        position = Position()
        incomplete = {
            1: {"depth": 2, "multipv": 1, "score": {"kind": "cp", "value": 80}, "pv": ["e2e4"]},
        }
        self.assertIsNone(select_opponent_move(
            position, incomplete, 1, expected_multipv=2, expected_depth=2, bestmove="e2e4",
        ))
        illegal = {
            1: {"depth": 2, "multipv": 1, "score": {"kind": "cp", "value": 80}, "pv": ["e2e4"]},
            2: {"depth": 2, "multipv": 2, "score": {"kind": "cp", "value": 40}, "pv": ["e2e5"]},
        }
        self.assertIsNone(select_opponent_move(
            position, illegal, 1, expected_multipv=2, expected_depth=2, bestmove="e2e4",
        ))


if __name__ == "__main__":
    unittest.main()
