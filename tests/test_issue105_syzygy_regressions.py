"""Syzygy supported-piece boundary regression tests for Issue #105."""

import unittest

from pychess_engine.position import Position
from pychess_engine.syzygy import SyzygyManager


class CountingReader:
    def __init__(self):
        self.wdl_calls = 0
        self.dtz_calls = 0

    def probe_wdl(self, board):
        self.wdl_calls += 1
        return 0

    def probe_dtz(self, board):
        self.dtz_calls += 1
        return 0

    def close(self):
        pass


class TestIssue105SyzygyPieceLimit(unittest.TestCase):
    def test_five_piece_limit_is_inclusive_and_six_pieces_are_rejected(self):
        manager = SyzygyManager(max_pieces=5)
        reader = CountingReader()
        manager.reader = reader

        five_piece = Position("4k3/7p/8/8/8/8/P7/3QK3 w - - 0 1")
        six_piece = Position("4k3/7p/8/8/8/8/P7/1N1QK3 w - - 0 1")
        self.assertEqual(sum(piece != "." for piece in five_piece.board), 5)
        self.assertEqual(sum(piece != "." for piece in six_piece.board), 6)

        self.assertEqual(manager.probe_wdl_leaf(five_piece), 0)
        self.assertEqual(reader.wdl_calls, 1)

        root_move, root_score = manager.probe_root(five_piece)
        self.assertIsNotNone(root_move)
        self.assertEqual(root_score, 0)
        self.assertGreater(reader.dtz_calls, 0)

        wdl_calls_before = reader.wdl_calls
        dtz_calls_before = reader.dtz_calls
        self.assertIsNone(manager.probe_wdl_leaf(six_piece))
        self.assertEqual(manager.probe_root(six_piece), (None, None))
        self.assertEqual(reader.wdl_calls, wdl_calls_before)
        self.assertEqual(reader.dtz_calls, dtz_calls_before)


if __name__ == "__main__":
    unittest.main()
