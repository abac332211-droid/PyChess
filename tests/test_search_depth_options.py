import unittest
from pathlib import Path
import re

from educational_arrows.server import (
    DEFAULT_DEPTH,
    MAX_DEPTH,
    annotate_depth_completion,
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

    def test_depth_warning_preserves_existing_multipv_warning(self):
        result = annotate_depth_completion(
            {"depth": 6, "complete": False, "warning": "لم تكتمل مجموعة MultiPV."},
            requested_depth=8,
        )
        self.assertFalse(result["depthReached"])
        self.assertIn("لم تكتمل مجموعة MultiPV.", result["warning"])
        self.assertIn("لم يصل البحث إلى العمق المطلوب 8", result["warning"])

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
