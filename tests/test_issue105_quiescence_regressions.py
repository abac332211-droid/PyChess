"""Additional Quiescence edge-case regression tests for Issue #105."""

import unittest

from pychess_engine.position import Position, move_to_uci
from pychess_engine.search import Searcher, _quiescence_legal_moves
from pychess_engine.tt import TranspositionTable


class TestIssue105QuiescenceRegressions(unittest.TestCase):
    def test_double_check_generates_all_legal_king_evasions_without_stand_pat(self):
        # Black rook e8 and bishop b4 both attack the white king on e1.
        position = Position("k3r3/8/8/8/1b6/8/8/4K3 w - - 0 1")
        self.assertTrue(position.in_check())

        legal = position.legal_moves()
        self.assertTrue(legal, "the double-check fixture must have a legal evasion")
        self.assertTrue(all(move_to_uci(move).startswith("e1") for move in legal))

        candidates, terminal = _quiescence_legal_moves(position, in_check=True)
        self.assertFalse(terminal)
        self.assertEqual(candidates, legal)

        root_hash = position.hash
        original_evaluate = position.evaluate
        evaluated_root = []

        def guarded_evaluate():
            if position.hash == root_hash:
                evaluated_root.append(True)
                raise AssertionError("Quiescence must not use stand-pat while in double check")
            return original_evaluate()

        position.evaluate = guarded_evaluate
        Searcher(position, TranspositionTable(1)).quiesce(-10**9, 10**9, 0)
        self.assertEqual(evaluated_root, [])


if __name__ == "__main__":
    unittest.main()
