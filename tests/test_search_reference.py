import unittest
from pathlib import Path

from tools.benchmark_search_reference import (
    DEFAULT_SUITE,
    load_epd_suite,
    move_matches_reference,
    summarize_depth_stability,
)


class TestSearchReferenceSuite(unittest.TestCase):
    def test_project_epd_suite_is_nonempty_unique_and_legal(self):
        records, digest = load_epd_suite(DEFAULT_SUITE)
        self.assertEqual(len(records), 6)
        self.assertEqual(len({item["id"] for item in records}), 6)
        self.assertEqual(len(digest), 64)
        self.assertTrue(all(item["fen"].count(" ") == 5 for item in records))

    def test_suite_includes_clock_sensitive_positions(self):
        records, _digest = load_epd_suite(DEFAULT_SUITE)
        by_id = {item["id"]: item for item in records}
        self.assertEqual(by_id["winning_promotion_over_draw"]["fen"].split()[4], "100")
        self.assertEqual(by_id["avoid_queen_losing_capture"]["am"], ["e4d5"])

    def test_depth_ladder_reports_bestmove_pv_and_cp_stability_without_claims(self):
        rows = [
            {
                "depth_requested": 1, "completed_depth": 1,
                "bestmove": "e2e4", "pv": ["e2e4", "e7e5"], "pv_valid": True,
                "score": {"kind": "cp", "value": 30},
            },
            {
                "depth_requested": 2, "completed_depth": 2,
                "bestmove": "d2d4", "pv": ["d2d4", "d7d5"], "pv_valid": True,
                "score": {"kind": "cp", "value": -10},
            },
            {
                "depth_requested": 3, "completed_depth": 3,
                "bestmove": "d2d4", "pv": ["d2d4", "d7d5", "c2c4"], "pv_valid": True,
                "score": {"kind": "cp", "value": -5},
            },
        ]

        report = summarize_depth_stability(rows)

        self.assertEqual(report["completed_depths"], [1, 2, 3])
        self.assertEqual(report["adjacent_completed_depth_pairs"], 2)
        self.assertEqual(report["bestmove_changes_between_adjacent_depths"], 1)
        self.assertFalse(report["bestmove_stable_across_completed_depths"])
        self.assertEqual(report["mean_pv_common_prefix_ratio"], 0.75)
        self.assertEqual(report["mean_absolute_cp_delta"], 22.5)
        self.assertEqual(report["cp_score_pairs"], 2)

    def test_depth_ladder_does_not_compare_across_missing_depths(self):
        rows = [
            {
                "depth_requested": 1, "completed_depth": 1, "bestmove": "e2e4",
                "pv": ["e2e4"], "pv_valid": True, "score": {"kind": "cp", "value": 0},
            },
            {
                "depth_requested": 2, "completed_depth": 1, "bestmove": "e2e4",
                "pv": ["e2e4"], "pv_valid": True, "score": {"kind": "cp", "value": 0},
            },
            {
                "depth_requested": 3, "completed_depth": 3, "bestmove": "d2d4",
                "pv": ["d2d4"], "pv_valid": True, "score": {"kind": "cp", "value": 10},
            },
        ]

        report = summarize_depth_stability(rows)

        self.assertEqual(report["completed_depths"], [1, 3])
        self.assertEqual(report["adjacent_completed_depth_pairs"], 0)
        self.assertIsNone(report["bestmove_stable_across_completed_depths"])

    def test_best_move_and_avoid_move_contract(self):
        records, _digest = load_epd_suite(DEFAULT_SUITE)
        by_id = {item["id"]: item for item in records}
        self.assertTrue(move_matches_reference(by_id["back_rank_mate"], "d1d8"))
        self.assertFalse(move_matches_reference(by_id["back_rank_mate"], "g1h1"))
        self.assertTrue(move_matches_reference(by_id["avoid_queen_losing_capture"], "e4d3"))
        self.assertFalse(move_matches_reference(by_id["avoid_queen_losing_capture"], "e4d5"))


if __name__ == "__main__":
    unittest.main()
