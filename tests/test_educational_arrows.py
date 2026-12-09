import unittest
from unittest.mock import patch

from educational_arrows.server import (
    EngineBridge,
    OPPONENT_PROFILES,
    parse_opponent_level,
    select_opponent_move,
    classify_candidates,
    legal_moves_for_square,
    parse_info_line,
    score_text,
)
from pychess_engine.position import move_to_uci

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


class EducationalArrowsTests(unittest.TestCase):
    def test_selected_piece_only_returns_legal_moves_for_side_to_move(self):
        _pos, moves = legal_moves_for_square(START, "e2")
        self.assertEqual({move_to_uci(move) for move in moves}, {"e2e3", "e2e4"})

    def test_wrong_side_piece_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "side to move"):
            legal_moves_for_square(START, "e7")

    def test_empty_square_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "No piece"):
            legal_moves_for_square(START, "e4")

    def test_score_bands_do_not_call_every_alternative_bad(self):
        candidates = [
            {"uci": "a2a3", "score": {"kind": "cp", "value": 30}},
            {"uci": "a2a4", "score": {"kind": "cp", "value": 0}},
            {"uci": "b2b3", "score": {"kind": "cp", "value": -80}},
            {"uci": "b2b4", "score": {"kind": "cp", "value": -220}},
        ]
        ordered = classify_candidates(candidates)
        self.assertEqual([item["color"] for item in ordered], ["green", "blue", "yellow", "red"])
        self.assertEqual(ordered[1]["gapCp"], 30)

    def test_positive_and_negative_mate_scores_are_labelled(self):
        self.assertIn("لصالحك", score_text({"kind": "mate", "value": 2}))
        self.assertIn("ضدك", score_text({"kind": "mate", "value": -3}))
        self.assertIn("الآن", score_text({"kind": "mate", "value": 0}))

    def test_mate_wins_are_ordered_by_mate_distance_not_centipawns(self):
        candidates = [
            {"uci": "a2a3", "score": {"kind": "cp", "value": 500}},
            {"uci": "a2a4", "score": {"kind": "mate", "value": 4}},
            {"uci": "b2b3", "score": {"kind": "mate", "value": 1}},
            {"uci": "b2b4", "score": {"kind": "mate", "value": -3}},
        ]
        ordered = classify_candidates(candidates)
        self.assertEqual([item["uci"] for item in ordered], ["b2b3", "a2a4", "a2a3", "b2b4"])
        self.assertEqual(ordered[1]["gapMate"], 3)
        self.assertIsNone(ordered[1]["gapCp"])
        self.assertIsNone(ordered[2]["gapCp"])
        self.assertIn("لا يثبت المات", ordered[2]["relativeText"])
        self.assertEqual(ordered[3]["color"], "red")

    def test_mate_loss_lines_prefer_longer_resistance_without_cp_gap(self):
        candidates = [
            {"uci": "a2a3", "score": {"kind": "mate", "value": -2}},
            {"uci": "a2a4", "score": {"kind": "mate", "value": -8}},
        ]
        ordered = classify_candidates(candidates)
        self.assertEqual([item["uci"] for item in ordered], ["a2a4", "a2a3"])
        self.assertEqual(ordered[1]["gapMate"], 6)
        self.assertIsNone(ordered[1]["gapCp"])
        self.assertIn("قبل أفضل خط مقاومة", ordered[1]["relativeText"])

    def test_uci_info_line_is_parsed_with_pv_and_multipv(self):
        parsed = parse_info_line("info depth 4 multipv 2 score cp -32 nodes 100 pv e2e4 e7e5")
        self.assertEqual(parsed["depth"], 4)
        self.assertEqual(parsed["multipv"], 2)
        self.assertEqual(parsed["score"], {"kind": "cp", "value": -32})
        self.assertEqual(parsed["pv"], ["e2e4", "e7e5"])

    def test_opponent_profiles_increase_search_budget_and_reduce_move_freedom(self):
        profiles = [OPPONENT_PROFILES[level] for level in range(1, 6)]
        self.assertEqual([profile["depth"] for profile in profiles], [2, 3, 4, 5, 6])
        self.assertEqual([profile["multipv"] for profile in profiles], [5, 4, 3, 2, 1])
        self.assertEqual([profile["max_loss_cp"] for profile in profiles], [300, 160, 80, 30, 0])

    def test_opponent_candidate_selection_is_stable_and_respects_cp_loss_window(self):
        legal = ["e7e5", "c7c5", "e7e6", "d7d5"]
        infos = {
            1: {"pv": ["e7e5"], "score": {"kind": "cp", "value": 100}},
            2: {"pv": ["c7c5"], "score": {"kind": "cp", "value": 0}},
            3: {"pv": ["e7e6"], "score": {"kind": "cp", "value": -150}},
            4: {"pv": ["d7d5"], "score": {"kind": "cp", "value": -900}},
        }
        first = select_opponent_move(infos, legal, 1, START, ["e2e4"])
        second = select_opponent_move(infos, legal, 1, START, ["e2e4"])
        self.assertEqual(first, second)
        self.assertIn(first, {"e7e5", "c7c5", "e7e6"})
        self.assertNotEqual(first, "d7d5")

    def test_opponent_never_selects_a_forced_loss_when_a_non_mating_line_exists(self):
        legal = ["e7e5", "c7c5", "e7e6"]
        infos = {
            1: {"pv": ["e7e5"], "score": {"kind": "cp", "value": 50}},
            2: {"pv": ["c7c5"], "score": {"kind": "cp", "value": -50}},
            3: {"pv": ["e7e6"], "score": {"kind": "mate", "value": -3}},
        }
        selected = select_opponent_move(infos, legal, 1, START, [])
        self.assertIn(selected, {"e7e5", "c7c5"})
        self.assertNotEqual(selected, "e7e6")

    def test_opponent_level_parser_rejects_invalid_and_boolean_values(self):
        for level in range(1, 6):
            self.assertEqual(parse_opponent_level({"opponentLevel": level}), level)
            self.assertEqual(parse_opponent_level({"opponentLevel": str(level)}), level)
        self.assertEqual(parse_opponent_level({}), 3)
        for value in (None, True, False, 0, 6, 1.5, [], {}, "2.5", "0", "6"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    parse_opponent_level({"opponentLevel": value})

    def test_level_search_uses_its_own_depth_and_multipv_budget(self):
        bridge = EngineBridge()
        info = {
            1: {"pv": ["e2e4"], "score": {"kind": "cp", "value": 30}},
            2: {"pv": ["d2d4"], "score": {"kind": "cp", "value": 0}},
            3: {"pv": ["g1f3"], "score": {"kind": "cp", "value": -10}},
            4: {"pv": ["c2c4"], "score": {"kind": "cp", "value": -20}},
            5: {"pv": ["f2f4"], "score": {"kind": "cp", "value": -30}},
        }
        def fake_search(fen, depth, searchmoves, multipv, token, history=None):
            self.assertEqual(fen, START)
            self.assertEqual(len(searchmoves), 20)
            return token, info, "d2d4"
        with patch.object(bridge, "_run_search", side_effect=fake_search) as search:
            selected = bridge.best_move_for_level(START, level=1)
        self.assertIn(selected, {"e2e4", "d2d4", "g1f3", "c2c4", "f2f4"})
        self.assertEqual(search.call_args.args[1], 2)
        self.assertEqual(search.call_args.args[3], 5)

        with patch.object(bridge, "_run_search", side_effect=fake_search) as search:
            selected = bridge.best_move_for_level(START, level=5)
        self.assertEqual(selected, "d2d4")
        self.assertEqual(search.call_args.args[1], 6)
        self.assertEqual(search.call_args.args[3], 1)

    def test_new_generation_invalidates_old_search_result(self):
        bridge = EngineBridge()
        older = bridge._begin_request()
        newer = bridge._begin_request()
        self.assertFalse(bridge.token_is_current(older))
        self.assertTrue(bridge.token_is_current(newer))


if __name__ == "__main__":
    unittest.main()
