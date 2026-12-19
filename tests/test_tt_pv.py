"""Tests distinguishing TT move-order hints from trusted PV continuations.

The intended contract is deliberately stricter than get_move(): PV continuation
requires a matching key, TT_EXACT, and sufficient remaining depth. A legal move
alone is not proof that it belongs to the current principal variation.
"""
import copy
import unittest

from pychess_engine.position import Position, clone_position, uci_to_move
from pychess_engine.search import Searcher, transposition_key
from pychess_engine.tt import TT_EXACT, TT_LOWER, TT_UPPER, TranspositionTable


def opening_child():
    root = Position()
    first = uci_to_move(root, "e2e4")
    if first is None:
        raise AssertionError("e2e4 must be legal in the initial position")
    child = clone_position(root)
    child.make_move(first)
    return root, first, child


class TestTrustedPVFromTranspositionTable(unittest.TestCase):
    def test_ordering_hint_is_not_a_pv_move_without_exact_sufficient_entry(self):
        root, first, child = opening_child()
        key = transposition_key(child, 1)
        candidate = child.legal_moves()[0]

        for flag in (TT_EXACT, TT_LOWER, TT_UPPER):
            with self.subTest(flag=flag):
                tt = TranspositionTable(1)
                tt.store(key, 2, 25, flag, candidate, 1)

                self.assertEqual(tt.get_move(key), candidate)
                self.assertIsNone(
                    tt.get_pv_move(key, required_depth=3),
                    "A move-ordering hint must not be promoted into an unproven PV",
                )

    def test_exact_sufficient_depth_entry_can_supply_pv_move(self):
        root, first, child = opening_child()
        key = transposition_key(child, 1)
        candidate = child.legal_moves()[0]
        tt = TranspositionTable(1)
        tt.store(key, 3, 25, TT_EXACT, candidate, 1)

        self.assertEqual(tt.get_move(key), candidate)
        self.assertEqual(tt.get_pv_move(key, required_depth=3), candidate)
        self.assertIsNone(tt.get_pv_move(key, required_depth=4))

    def test_extract_pv_rejects_legal_but_shallow_non_best_old_move(self):
        root, first, child = opening_child()
        current_search = Searcher(
            clone_position(child), TranspositionTable(1)
        )
        current_best, _ = current_search.search_with_pv(max_depth=3, silent=True)
        self.assertIsNotNone(current_best)

        old_legal_move = next(
            move for move in child.legal_moves() if move != current_best
        )
        self.assertIn(old_legal_move, child.legal_moves())

        tt = TranspositionTable(1)
        tt.store(
            transposition_key(child, 1), 2, 0, TT_EXACT, old_legal_move, 1
        )
        before = copy.deepcopy(root.__dict__)

        pv = Searcher(root, tt).extract_pv(first_move=first, depth=4)

        self.assertEqual(pv, [first])
        self.assertEqual(root.__dict__, before)
        self.assertNotEqual(old_legal_move, current_best)

    def test_extract_pv_rejects_illegal_move_even_when_entry_is_exact_and_deep(self):
        root, first, child = opening_child()
        illegal = (0, 63, None)
        self.assertNotIn(illegal, child.legal_moves())

        tt = TranspositionTable(1)
        tt.store(transposition_key(child, 1), 8, 0, TT_EXACT, illegal, 1)

        self.assertEqual(
            Searcher(root, tt).extract_pv(first_move=first, depth=8),
            [first],
        )

    def test_extract_pv_rejects_lower_bound_continuation(self):
        root, first, child = opening_child()
        move = child.legal_moves()[0]
        tt = TranspositionTable(1)
        tt.store(transposition_key(child, 1), 8, 0, TT_LOWER, move, 1)

        self.assertEqual(
            Searcher(root, tt).extract_pv(first_move=first, depth=8),
            [first],
        )

    def test_extract_pv_rejects_upper_bound_continuation(self):
        root, first, child = opening_child()
        move = child.legal_moves()[0]
        tt = TranspositionTable(1)
        tt.store(transposition_key(child, 1), 8, 0, TT_UPPER, move, 1)

        self.assertEqual(
            Searcher(root, tt).extract_pv(first_move=first, depth=8),
            [first],
        )

    def test_extract_pv_accepts_exact_entry_only_when_depth_is_sufficient(self):
        root, first, child = opening_child()
        move = child.legal_moves()[0]
        key = transposition_key(child, 1)

        shallow_tt = TranspositionTable(1)
        shallow_tt.store(key, 2, 0, TT_EXACT, move, 1)
        self.assertEqual(
            Searcher(root, shallow_tt).extract_pv(first_move=first, depth=4),
            [first],
        )

        adequate_tt = TranspositionTable(1)
        adequate_tt.store(key, 3, 0, TT_EXACT, move, 1)
        self.assertEqual(
            Searcher(root, adequate_tt).extract_pv(first_move=first, depth=4),
            [first, move],
        )

    def test_extract_pv_walks_multiple_entries_with_decreasing_depth_and_legal_states(self):
        root = Position()
        first = uci_to_move(root, "e2e4")
        self.assertIsNotNone(first)

        line_position = clone_position(root)
        tt = TranspositionTable(1)

        undo = line_position.make_move(first)
        reply = uci_to_move(line_position, "e7e5")
        self.assertIsNotNone(reply)
        key_after_first = transposition_key(line_position, 1)
        tt.store(key_after_first, 3, 0, TT_EXACT, reply, 1)

        line_position.make_move(reply)
        white_reply = uci_to_move(line_position, "g1f3")
        self.assertIsNotNone(white_reply)
        key_after_second = transposition_key(line_position, 2)
        tt.store(key_after_second, 2, 0, TT_EXACT, white_reply, 2)

        line_position.make_move(white_reply)
        black_reply = uci_to_move(line_position, "b8c6")
        self.assertIsNotNone(black_reply)
        key_after_third = transposition_key(line_position, 3)
        tt.store(key_after_third, 1, 0, TT_EXACT, black_reply, 3)

        before = copy.deepcopy(root.__dict__)
        pv = Searcher(root, tt).extract_pv(first_move=first, depth=4)

        self.assertEqual(pv, [first, reply, white_reply, black_reply])
        self.assertEqual(root.__dict__, before)

        validation_position = clone_position(root)
        for index, move in enumerate(pv):
            with self.subTest(ply=index):
                self.assertIn(
                    move, validation_position.legal_moves(),
                    "Every PV move must be legal in the position produced by prior PV moves",
                )
            validation_position.make_move(move)


if __name__ == "__main__":
    unittest.main()
