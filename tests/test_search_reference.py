import unittest
from pathlib import Path

from tools.benchmark_search_reference import (
    DEFAULT_SUITE,
    load_epd_suite,
    move_matches_reference,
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
        self.assertNotIn("avoid_queen_losing_capture", by_id["winning_promotion_over_draw"]["id"])

    def test_best_move_and_avoid_move_contract(self):
        records, _digest = load_epd_suite(DEFAULT_SUITE)
        by_id = {item["id"]: item for item in records}
        self.assertTrue(move_matches_reference(by_id["back_rank_mate"], "d1d8"))
        self.assertFalse(move_matches_reference(by_id["back_rank_mate"], "g1h1"))
        self.assertTrue(move_matches_reference(by_id["avoid_losing_check_evasion_capture"], "e4d3"))
        self.assertFalse(move_matches_reference(by_id["avoid_losing_check_evasion_capture"], "c3f6"))


if __name__ == "__main__":
    unittest.main()
