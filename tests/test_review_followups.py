import io
import threading
import unittest
from unittest.mock import patch

from educational_arrows.explain import build_move_explanation
from pychess_engine.constants import TABLEBASE_WIN_SCORE
from pychess_engine.position import Position, clone_position, uci_to_move
from pychess_engine.search import Searcher
from pychess_engine.syzygy import SYZYGY_AVAILABLE, SyzygyManager
from pychess_engine.tt import TranspositionTable
from pychess_engine.uci import EngineState, handle_go, parse_go


class _FakeReader:
    def __init__(self, dtz=4):
        self.dtz = dtz

    def probe_dtz(self, board):
        return self.dtz

    def probe_wdl(self, board):
        raise AssertionError("probe_root must use DTZ")

    def close(self):
        pass


class _ObservedLock:
    def __init__(self):
        self._lock = threading.Lock()
        self.entries = 0

    def __enter__(self):
        self._lock.acquire()
        self.entries += 1
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self._lock.release()


class TestReviewFollowups(unittest.TestCase):
    @unittest.skipUnless(SYZYGY_AVAILABLE, "python-chess not installed")
    def test_syzygy_child_claim_is_a_score_ceiling_not_a_forced_draw(self):
        # One full reversible cycle has occurred. The root position is now the
        # second occurrence of X, not yet claimable. After Kb1-a1, Black can
        # announce Kg8-h8 and create the third occurrence of the initial board.
        position = Position("7k/8/8/8/8/8/8/K1R5 w - - 0 1", strict_fen=True)
        cycle = ("a1b1", "h8g8", "b1a1", "g8h8")
        for token in cycle + ("a1b1", "h8g8"):
            move = uci_to_move(position, token)
            self.assertIsNotNone(move, token)
            position.make_move(move)

        self.assertIsNone(position.automatic_draw_status())
        self.assertEqual(position.draw_claim_options(), [])
        candidate = uci_to_move(position, "b1a1")
        self.assertIsNotNone(candidate)
        child = clone_position(position)
        child.make_move(candidate)
        self.assertTrue(any(
            option["claim"] == "threefold_repetition"
            and option["move"] == "g8h8"
            for option in child.draw_claim_options()
        ))

        manager = SyzygyManager(max_pieces=3)
        manager.reader = _FakeReader(dtz=4)  # Without the claim, root is losing.
        move, score = manager.probe_root(position)
        self.assertIsNotNone(move)
        self.assertLess(
            score, 0,
            "an opponent's optional claim must not erase a tablebase win for that opponent",
        )
        self.assertEqual(score, -(TABLEBASE_WIN_SCORE - 4))

    def _assert_terminal_position_bypasses_opening_book(self, position):
        engine = EngineState()
        engine.own_book = True
        engine.deterministic = True
        self.assertIsNotNone(
            engine.book.probe(position, deterministic=True),
            "fixture must collide with an opening-book position",
        )
        output = io.StringIO()
        searcher = handle_go(
            engine, position, parse_go(position, "go depth 1".split()),
            output_stream=output, error_stream=io.StringIO(),
        )
        self.assertIsNotNone(searcher, "terminal board must reach terminal search, not book")
        self.assertTrue(searcher.done_event.wait(timeout=3.0))
        self.assertNotIn("info string book move", output.getvalue())
        self.assertIn("bestmove 0000", output.getvalue())

    def test_opening_book_cannot_override_fivefold_repetition(self):
        position = Position()
        cycle = ("g1f3", "g8f6", "f3g1", "f6g8")
        for token in cycle * 4:
            move = uci_to_move(position, token)
            self.assertIsNotNone(move, token)
            position.make_move(move)
        self.assertEqual(position.automatic_draw_status(), "fivefold_repetition")
        self._assert_terminal_position_bypasses_opening_book(position)

    def test_opening_book_cannot_override_seventyfive_move_rule(self):
        position = Position(
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 150 80",
            strict_fen=True,
        )
        self.assertEqual(position.automatic_draw_status(), "seventyfive_moves")
        self._assert_terminal_position_bypasses_opening_book(position)

    def test_capture_promotion_is_in_the_main_arabic_move_description(self):
        position = Position(
            "3r2k1/4P3/8/8/8/8/8/6K1 w - - 0 1",
            strict_fen=True,
        )
        move = uci_to_move(position, "e7d8q")
        self.assertIsNotNone(move)
        explanation = build_move_explanation(
            position, move, pv=["e7d8q"], depth=1
        )
        self.assertIn("يأخذ القلعة", explanation["description"])
        self.assertIn(
            "يرقّي البيدق إلى الوزير",
            explanation["description"],
        )
        self.assertTrue(any(
            reason["code"] == "promotion" for reason in explanation["reasons"]
        ))

    def test_leaf_claim_is_optional_and_compared_with_opponent_continuation(self):
        from unittest.mock import Mock

        # Evaluation is from the child side-to-move perspective. If that side
        # is winning, it continues and declines the draw claim. If losing, it
        # takes the claim instead.
        for child_score, expected_parent_score in ((180, -180), (-180, 0)):
            with self.subTest(child_score=child_score):
                pos = Mock()
                pos.make_move.return_value = object()
                pos.in_check.return_value = False
                pos.has_legal_move.return_value = True
                pos.is_insufficient_material.return_value = False
                pos.is_fivefold_repetition.return_value = False
                pos.halfmove = 0
                pos.is_search_repetition.return_value = False
                pos.has_draw_claim_option.return_value = True
                pos.evaluate.return_value = child_score

                searcher = Searcher(pos, TranspositionTable(1))
                value = searcher._eval_best_evasion_leaf(
                    [(0, 1, None)], ply=20, claim_available=False
                )

                self.assertEqual(value, expected_parent_score)
                pos.evaluate.assert_called_once_with()
                pos.unmake_move.assert_called_once()

    def test_iteration_deadline_and_info_output_use_locked_clock_snapshots(self):
        searcher = Searcher(
            Position(),
            TranspositionTable(1),
            movetime=float("inf"),
            output_stream=io.StringIO(),
        )
        observed_lock = _ObservedLock()
        searcher.time_control_lock = observed_lock
        legal_move = searcher.pos.legal_moves()[0]

        # Keep this focused on the clock reads at the end of an iteration:
        # normal negamax and PV work are replaced with deterministic fixtures.
        def fake_negamax(depth, alpha, beta, ply):
            searcher.best = legal_move
            return 0

        searcher.negamax = fake_negamax
        searcher.extract_pv = lambda first_move=None, depth=None: [first_move]
        best, pv = searcher.search_with_pv(max_depth=1, silent=True)
        self.assertEqual(best, legal_move)
        self.assertEqual(pv, [legal_move])
        self.assertEqual(
            observed_lock.entries, 1,
            "the per-iteration deadline must snapshot start/limit under the shared lock",
        )

        searcher._print_info(1, [(0, [legal_move])])
        self.assertEqual(
            observed_lock.entries, 2,
            "UCI info elapsed time must snapshot the clock origin under the shared lock",
        )

    def test_ponderhit_and_search_timeout_share_one_time_control_lock(self):
        searcher = Searcher(
            Position(),
            TranspositionTable(1),
            movetime=float("inf"),
            is_ponder=True,
            real_budget=0.5,
        )
        observed_lock = _ObservedLock()
        searcher.time_control_lock = observed_lock

        with patch(
            "pychess_engine.search.time.monotonic",
            side_effect=(100.0, 100.25),
        ):
            searcher.on_ponderhit()
            self.assertEqual(searcher.start, 100.0)
            self.assertEqual(searcher.limit, 0.5)
            self.assertIsNone(searcher.real_budget)
            self.assertTrue(searcher.ponder_hit_event.is_set())

            searcher.nodes = 1023
            searcher._tick()

        self.assertEqual(
            observed_lock.entries, 2,
            "ponderhit writes and _tick reads the start/limit pair under the same lock",
        )
        self.assertFalse(searcher.stop)


if __name__ == "__main__":
    unittest.main()
