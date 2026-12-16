import unittest
from pathlib import Path
import re
from unittest.mock import patch

from educational_arrows.server import (
    DEFAULT_DEPTH,
    MAX_DEPTH,
    START_FEN,
    analyze_payload,
    annotate_depth_completion,
    best_move_payload,
    parse_request_depth,
)


ROOT = Path(__file__).resolve().parents[1]


class SearchDepthOptionTests(unittest.TestCase):
    def test_server_keeps_depth_three_default_and_eight_maximum(self):
        self.assertEqual(DEFAULT_DEPTH, 3)
        self.assertEqual(MAX_DEPTH, 8)
        self.assertEqual(parse_request_depth({}), 3)

    def test_server_accepts_new_depths_six_through_eight(self):
        for depth in (6, 7, 8):
            with self.subTest(depth=depth):
                self.assertEqual(parse_request_depth({"depth": depth}), depth)
                self.assertEqual(parse_request_depth({"depth": str(depth)}), depth)

    def test_server_preserves_existing_lower_and_upper_bounds(self):
        for value in (0, 9, -1, 1.5, True, False, "8.0", "eight"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    parse_request_depth({"depth": value})

    def test_requested_depth_is_distinct_from_complete_multipv_iteration(self):
        partial = annotate_depth_completion(
            {"depth": 4, "complete": True, "warning": None},
            requested_depth=8,
        )
        self.assertEqual(partial["requestedDepth"], 8)
        self.assertEqual(partial["depth"], 4)
        self.assertFalse(partial["depthReached"])
        # "complete" describes the MultiPV root set at depth 4, not reaching depth 8.
        self.assertTrue(partial["complete"])
        self.assertIn("لم يصل البحث إلى العمق المطلوب 8", partial["warning"])

        reached = annotate_depth_completion(
            {"depth": 8, "complete": True, "warning": None},
            requested_depth=8,
        )
        self.assertEqual(reached["requestedDepth"], 8)
        self.assertTrue(reached["depthReached"])
        self.assertIsNone(reached["warning"])

    def test_cancelled_selected_piece_result_does_not_receive_depth_warning(self):
        stale = {"stale": True, "generation": 17}
        result = annotate_depth_completion(stale, requested_depth=8)
        self.assertIs(result, stale)
        self.assertNotIn("requestedDepth", result)
        self.assertNotIn("depthReached", result)
        self.assertNotIn("warning", result)

    @patch("educational_arrows.server.ENGINE.analyze_moves")
    def test_selected_piece_api_keeps_cancelled_result_stale_without_depth_warning(self, mocked_analyze):
        mocked_analyze.return_value = {"stale": True, "generation": 23}
        result = analyze_payload({
            "fen": START_FEN, "from": "e2", "depth": 8,
            "clientId": "depth-cancel-test", "requestId": 1,
        })
        self.assertTrue(result["stale"])
        self.assertNotIn("warning", result)
        self.assertNotIn("depthReached", result)

    def test_depth_warning_preserves_existing_multipv_warning(self):
        result = annotate_depth_completion(
            {"depth": 6, "complete": False, "warning": "لم تكتمل مجموعة MultiPV."},
            requested_depth=8,
        )
        self.assertFalse(result["depthReached"])
        self.assertIn("لم تكتمل مجموعة MultiPV.", result["warning"])
        self.assertIn("لم يصل البحث إلى العمق المطلوب 8", result["warning"])

    @patch("educational_arrows.server.ENGINE.analyze_moves")
    def test_selected_piece_api_reports_partial_depth_truthfully(self, mocked_analyze):
        mocked_analyze.return_value = {
            "depth": 4,
            "complete": True,
            "legalMoveCount": 2,
            "moves": [],
            "warning": None,
        }
        result = analyze_payload({"fen": START_FEN, "from": "e2", "depth": 8})
        self.assertEqual(result["requestedDepth"], 8)
        self.assertEqual(result["depth"], 4)
        self.assertFalse(result["depthReached"])
        self.assertTrue(result["complete"])
        self.assertIn("لم يصل البحث إلى العمق المطلوب 8", result["warning"])

    @patch("educational_arrows.server.ENGINE.best_move_analysis")
    def test_best_move_api_warns_when_valid_pv_is_shallower_than_requested(self, mocked_best_move):
        first = {
            "depth": 4, "multipv": 1, "score": {"kind": "cp", "value": 25},
            "pv": ["e2e4", "e7e5"],
        }
        second = {
            "depth": 4, "multipv": 2, "score": {"kind": "cp", "value": 10},
            "pv": ["d2d4", "d7d5"],
        }
        mocked_best_move.return_value = {
            "bestmove": "e2e4", "info": first, "infos": {1: first, 2: second},
        }
        result = best_move_payload({"fen": START_FEN, "depth": 8})
        self.assertEqual(result["requestedDepth"], 8)
        self.assertEqual(result["depth"], 4)
        self.assertFalse(result["depthReached"])
        self.assertEqual(result["uci"], "e2e4")
        self.assertIn("لم يصل البحث إلى العمق المطلوب 8", result["warning"])

    @patch("educational_arrows.server.ENGINE.best_move_analysis")
    def test_best_move_api_marks_requested_depth_reached_when_exact(self, mocked_best_move):
        first = {
            "depth": 8, "multipv": 1, "score": {"kind": "cp", "value": 25},
            "pv": ["e2e4", "e7e5"],
        }
        second = {
            "depth": 8, "multipv": 2, "score": {"kind": "cp", "value": 10},
            "pv": ["d2d4", "d7d5"],
        }
        mocked_best_move.return_value = {
            "bestmove": "e2e4", "info": first, "infos": {1: first, 2: second},
        }
        result = best_move_payload({"fen": START_FEN, "depth": 8})
        self.assertTrue(result["depthReached"])
        self.assertIsNone(result["warning"])

    def test_web_and_android_depth_selectors_are_identical_and_offer_two_to_eight(self):
        paths = (
            ROOT / "web" / "index.html",
            ROOT / "android" / "app" / "src" / "main" / "assets" / "www" / "index.html",
        )
        selectors = []
        for path in paths:
            html = path.read_text(encoding="utf-8")
            match = re.search(r'<select id="depth">(.*?)</select>', html, flags=re.S)
            self.assertIsNotNone(match, str(path))
            options = re.findall(r'<option value="([0-9]+)"([^>]*)>', match.group(1))
            selectors.append(options)
        self.assertEqual(selectors[0], selectors[1])
        self.assertEqual([value for value, _attrs in selectors[0]], ["2", "3", "4", "5", "6", "7", "8"])
        selected = [value for value, attrs in selectors[0] if re.search(r"\bselected\b", attrs)]
        self.assertEqual(selected, ["3"])


if __name__ == "__main__":
    unittest.main()
