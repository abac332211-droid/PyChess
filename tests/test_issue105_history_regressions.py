"""Focused regression tests for Issue #105 search-history correctness."""

import unittest

from pychess_engine.position import Position, uci_to_move
from pychess_engine.search import transposition_key


class TestIssue105HistoryRegressions(unittest.TestCase):
    def test_tt_key_distinguishes_same_board_and_clock_with_different_repetition_history(self):
        cycle = ("g1f3", "g8f6", "f3g1", "f6g8")
        walked = Position()
        for token in cycle * 2:
            move = uci_to_move(walked, token)
            self.assertIsNotNone(move, token)
            walked.make_move(move)

        # Same board, side to move, castling rights, EP square and halfmove
        # clock, but the walked position carries a genuine repetition history.
        same_snapshot_without_history = Position(
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 8 5"
        )
        self.assertEqual(walked.hash, same_snapshot_without_history.hash)
        self.assertEqual(walked.halfmove, same_snapshot_without_history.halfmove)
        self.assertEqual(walked.to_fen(), same_snapshot_without_history.to_fen())
        self.assertNotEqual(
            transposition_key(walked),
            transposition_key(same_snapshot_without_history),
            "TT identity must include repetition context, not only the board and fifty-move clock",
        )


if __name__ == "__main__":
    unittest.main()
