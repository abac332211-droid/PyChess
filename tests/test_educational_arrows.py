import unittest

from educational_arrows.server import (
    EngineBridge,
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

    def test_uci_info_line_is_parsed_with_pv_and_multipv(self):
        parsed = parse_info_line("info depth 4 multipv 2 score cp -32 nodes 100 pv e2e4 e7e5")
        self.assertEqual(parsed["depth"], 4)
        self.assertEqual(parsed["multipv"], 2)
        self.assertEqual(parsed["score"], {"kind": "cp", "value": -32})
        self.assertEqual(parsed["pv"], ["e2e4", "e7e5"])

    def test_new_generation_invalidates_old_search_result(self):
        bridge = EngineBridge()
        older = bridge._begin_request()
        newer = bridge._begin_request()
        self.assertFalse(bridge.token_is_current(older))
        self.assertTrue(bridge.token_is_current(newer))


if __name__ == "__main__":
    unittest.main()
