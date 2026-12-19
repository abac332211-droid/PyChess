import unittest

from pychess_engine.position import Position
from tools.profile_search import (
    PROFILE_POSITIONS,
    parse_completed_depth,
    profile_rows_from_stats,
)


class SearchProfileTests(unittest.TestCase):
    def test_profile_corpus_contains_legal_positions(self):
        self.assertEqual(len(PROFILE_POSITIONS), 3)
        for name, fen in PROFILE_POSITIONS:
            with self.subTest(position=name):
                self.assertTrue(Position(fen).legal_moves())

    def test_completed_depth_parser_ignores_non_info_and_malformed_lines(self):
        output = "\n".join((
            "uciok",
            "info depth 4 score cp 18 nodes 100 pv e2e4",
            "info depth malformed score cp 0",
            "info depth 6 multipv 1 score cp 22 nodes 200 pv d2d4",
            "bestmove d2d4",
        ))
        self.assertEqual(parse_completed_depth(output), 6)
        self.assertEqual(parse_completed_depth("bestmove 0000\ninfo string stopped"), 0)

    def test_profile_rows_sort_by_cumulative_time_and_keep_repo_paths(self):
        stats = {
            (
                "/workspace/PyChess/pychess_engine/search.py",
                309,
                "negamax",
            ): (2, 5, 0.10, 0.80, {}),
            (
                "/workspace/PyChess/pychess_engine/position.py",
                500,
                "legal_moves",
            ): (4, 9, 0.20, 0.45, {}),
            (
                "/usr/lib/python3.12/threading.py",
                10,
                "wait",
            ): (1, 1, 0.30, 0.30, {}),
        }
        rows = profile_rows_from_stats(stats)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["file"], "pychess_engine/search.py")
        self.assertEqual(rows[0]["function"], "negamax")
        self.assertEqual(rows[1]["file"], "pychess_engine/position.py")

    def test_profile_rows_reject_nonpositive_limit(self):
        with self.assertRaises(ValueError):
            profile_rows_from_stats({}, limit=0)


if __name__ == "__main__":
    unittest.main()
