import copy
import unittest

from pychess_engine.position import Position
from pychess_engine.search import Searcher
from pychess_engine.tt import TranspositionTable


class QuiescenceGenerationTests(unittest.TestCase):
    def _record_legal_move_requests(self, position):
        calls = []
        original = position.legal_moves

        def recording(captures_only=False):
            calls.append(captures_only)
            return original(captures_only)

        position.legal_moves = recording
        return calls

    def test_non_check_quiescence_requests_captures_only(self):
        position = Position()
        calls = self._record_legal_move_requests(position)
        searcher = Searcher(position, TranspositionTable(1))

        searcher.quiesce(-10**9, 10**9, 0)

        self.assertTrue(calls)
        self.assertIs(
            calls[0],
            True,
            "non-check quiescence should generate captures/promotions, not every quiet legal move",
        )

    def test_in_check_quiescence_still_generates_all_evasions(self):
        position = Position("4k3/8/8/8/8/8/4R3/4K3 b - - 0 1")
        self.assertTrue(position.in_check())
        calls = self._record_legal_move_requests(position)
        searcher = Searcher(position, TranspositionTable(1))

        searcher.quiesce(-10**9, 10**9, 1)

        self.assertTrue(calls)
        self.assertIs(
            calls[0],
            False,
            "a checked side needs the complete legal evasion set",
        )

    def test_no_capture_position_checks_for_stalemate_without_full_move_list(self):
        position = Position()
        calls = self._record_legal_move_requests(position)
        searcher = Searcher(position, TranspositionTable(1))

        score = searcher.quiesce(-10**9, 10**9, 0)

        self.assertEqual(score, position.evaluate())
        self.assertEqual(
            calls,
            [True],
            "a quiet non-stalemate position should use has_legal_move instead of materializing all legal moves",
        )

    def test_stalemate_without_captures_is_still_detected(self):
        position = Position("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1")
        self.assertFalse(position.in_check())
        self.assertFalse(position.legal_moves())
        searcher = Searcher(position, TranspositionTable(1))

        self.assertEqual(searcher.quiesce(-10**9, 10**9, 1), 0)

    def test_position_state_is_restored_when_capture_generation_is_used(self):
        position = Position("4k3/8/8/3p4/4P3/8/8/4K3 w - - 0 1")
        before = copy.deepcopy(position.__dict__)
        searcher = Searcher(position, TranspositionTable(1))

        searcher.quiesce(-10**9, 10**9, 0)

        self.assertEqual(position.__dict__, before)


if __name__ == "__main__":
    unittest.main()
