"""Focused Gate 3B regression evidence: GHI/TT, null move, Syzygy and UCI."""

import io
import threading
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from pychess_engine.position import Position, clone_position, uci_to_move
from pychess_engine.search import SearchConfig, Searcher, transposition_key
from pychess_engine.syzygy import SYZYGY_AVAILABLE, SyzygyManager
from pychess_engine.tt import TT_EXACT, TranspositionTable
from pychess_engine.uci import EngineState, uci_loop

try:
    import chess
except ImportError:
    chess = None


def play(position, moves):
    for token in moves:
        move = uci_to_move(position, token)
        if move is None:
            raise AssertionError("illegal fixture move: " + token)
        position.make_move(move)


def position_state(position):
    return (
        tuple(position.board),
        position.turn,
        position.ep,
        position.halfmove,
        position.hash,
        tuple(position.history),
        position.rep_floor,
        position.rep_context,
        position.to_fen(),
    )


class TestGate3BRepetitionHistoryAndSearch(unittest.TestCase):
    def test_same_board_and_clock_with_different_history_never_reuses_tt_score(self):
        repeated = Position()
        play(
            repeated,
            ("g1f3", "g8f6", "f3g1", "f6g8") * 2,
        )

        non_repeated = Position()
        play(
            non_repeated,
            (
                "g1f3", "g8f6", "b1c3", "b8c6",
                "f3g1", "f6g8", "c3b1", "c6b8",
            ),
        )

        self.assertEqual(repeated.board, non_repeated.board)
        self.assertEqual(repeated.hash, non_repeated.hash)
        self.assertEqual(repeated.halfmove, non_repeated.halfmove)
        self.assertTrue(repeated.is_threefold())
        self.assertFalse(non_repeated.is_threefold())

        repeated_child = clone_position(repeated)
        non_repeated_child = clone_position(non_repeated)
        repeated_child.make_move(uci_to_move(repeated_child, "g1f3"))
        non_repeated_child.make_move(uci_to_move(non_repeated_child, "g1f3"))

        self.assertEqual(repeated_child.board, non_repeated_child.board)
        self.assertEqual(repeated_child.hash, non_repeated_child.hash)
        self.assertEqual(repeated_child.halfmove, non_repeated_child.halfmove)
        self.assertTrue(repeated_child.is_threefold())
        self.assertFalse(non_repeated_child.is_threefold())

        repeated_key = transposition_key(repeated_child, 1)
        non_repeated_key = transposition_key(non_repeated_child, 1)
        self.assertNotEqual(repeated_key, non_repeated_key)

        tt = TranspositionTable(1)
        tt.store(repeated_key, 8, 7777, TT_EXACT, None, 1)
        self.assertIsNone(
            tt.probe(non_repeated_key, 3, -10, -1, 1)[0],
            "A score from a threefold history must not leak into another history",
        )

        class NullMoveRecordingSearcher(Searcher):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.null_probe_seen = False
                self._original_board = tuple(self.pos.board)
                self._original_clock = self.pos.halfmove

            def negamax(self, depth, alpha, beta, ply, can_null=True):
                if (
                    ply == 2
                    and not can_null
                    and self.pos.halfmove == self._original_clock + 1
                    and tuple(self.pos.board) == self._original_board
                ):
                    self.null_probe_seen = True
                return super().negamax(depth, alpha, beta, ply, can_null)

        non_repeated_child.evaluate = lambda: 0
        config = SearchConfig(
            use_tt=True,
            use_quiesce=False,
            use_null_move=True,
            use_lmr=True,
            use_pvs=True,
            use_aspiration=False,
            use_killers_history=False,
        )
        searcher = NullMoveRecordingSearcher(
            non_repeated_child, tt, multipv=1, config=config, movetime=10.0
        )
        score = searcher.negamax(3, -10, -1, 1)
        self.assertNotEqual(score, 7777)
        self.assertTrue(
            searcher.null_probe_seen,
            "The depth-3 child search must exercise its Null Move probe",
        )

        class RecordingMultiPVSearcher(Searcher):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.iterations = []

            def _print_info(self, depth, pvs):
                self.iterations.append((depth, pvs))

        multipv = RecordingMultiPVSearcher(
            clone_position(non_repeated_child),
            TranspositionTable(2),
            multipv=2,
            config=config,
            movetime=10.0,
        )
        best, best_pv = multipv.search_with_pv(max_depth=3, silent=False)
        self.assertIsNotNone(best)
        self.assertTrue(best_pv)
        self.assertTrue(multipv.iterations)
        _depth, lines = multipv.iterations[-1]
        self.assertEqual(len(lines), 2)
        self.assertNotEqual(lines[0][1][0], lines[1][1][0])
        for _score, pv in lines:
            position = clone_position(non_repeated_child)
            for move in pv:
                self.assertIn(move, position.legal_moves())
                position.make_move(move)

    def test_null_move_really_crosses_98_to_99_and_restores_state(self):
        fen = "4k3/8/8/8/8/8/3r4/4K3 b - - 98 50"
        position = Position(fen)
        position.evaluate = lambda: 0
        before = position_state(position)

        class ObservingSearcher(Searcher):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.observed = []

            def negamax(self, depth, alpha, beta, ply, can_null=True):
                if (
                    ply == 2
                    and not can_null
                    and self.pos.halfmove == 99
                ):
                    self.observed.append(
                        (
                            self.pos.turn,
                            len(self.pos.history),
                            self.pos.rep_floor,
                            tuple(self.pos.board),
                        )
                    )
                return super().negamax(depth, alpha, beta, ply, can_null)

        config = SearchConfig(
            use_tt=False,
            use_quiesce=False,
            use_null_move=True,
            use_lmr=False,
            use_pvs=False,
            use_aspiration=False,
            use_killers_history=False,
        )
        searcher = ObservingSearcher(position, TranspositionTable(1), config=config)
        searcher.negamax(3, -10, -1, 1)
        self.assertEqual(len(searcher.observed), 1)
        turn, history_length, rep_floor, board = searcher.observed[0]
        self.assertEqual(turn, "w")
        self.assertEqual(history_length, len(before[5]) + 1)
        self.assertEqual(rep_floor, history_length)
        self.assertEqual(board, before[0])
        self.assertEqual(position_state(position), before)

        exceptional_position = Position(fen)
        exceptional_position.evaluate = lambda: 0
        exceptional_before = position_state(exceptional_position)

        class ExplodingSearcher(Searcher):
            def negamax(self, depth, alpha, beta, ply, can_null=True):
                if ply == 2 and not can_null and self.pos.halfmove == 99:
                    raise RuntimeError("injected null-probe failure")
                return super().negamax(depth, alpha, beta, ply, can_null)

        exploding = ExplodingSearcher(
            exceptional_position, TranspositionTable(1), config=config
        )
        with self.assertRaisesRegex(RuntimeError, "injected null-probe failure"):
            exploding.negamax(3, -10, -1, 1)
        self.assertEqual(position_state(exceptional_position), exceptional_before)


    def test_null_move_at_98_does_not_fabricate_claim_when_zeroing_move_exists(self):
        fixtures = (
            (
                "capture",
                "4k3/8/8/8/8/3N4/3r4/K7 b - - 98 50",
                "d2d3",
            ),
            (
                "pawn",
                "4k3/8/8/8/3p4/8/3r4/K7 b - - 98 50",
                "d4d3",
            ),
        )

        class NullMoveRecordingSearcher(Searcher):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.null_probe_seen = False
                self.original_board = tuple(self.pos.board)

            def negamax(self, depth, alpha, beta, ply, can_null=True):
                if (
                    ply == 2
                    and not can_null
                    and self.pos.halfmove == 99
                    and tuple(self.pos.board) == self.original_board
                ):
                    self.null_probe_seen = True
                return super().negamax(depth, alpha, beta, ply, can_null)

        config = SearchConfig(
            use_tt=False,
            use_quiesce=False,
            use_null_move=True,
            use_lmr=False,
            use_pvs=False,
            use_aspiration=False,
            use_killers_history=False,
        )

        for label, fen, zeroing_uci in fixtures:
            with self.subTest(zeroing_move=label):
                position = Position(fen)
                position.evaluate = lambda: 0
                zeroing_move = uci_to_move(position, zeroing_uci)
                self.assertIsNotNone(zeroing_move)
                self.assertIn(zeroing_move, position.legal_moves())
                before = position_state(position)

                searcher = NullMoveRecordingSearcher(
                    position, TranspositionTable(1), config=config
                )
                searcher.negamax(3, -10, -1, 1)

                self.assertFalse(
                    searcher.null_probe_seen,
                    "A synthetic 98-to-99 pass must not hide a legal clock-reset move",
                )
                self.assertEqual(position_state(position), before)


@unittest.skipUnless(SYZYGY_AVAILABLE, "python-chess not installed")
class TestGate3BSyzygyTransitions(unittest.TestCase):
    class RecordingReader:
        def __init__(self):
            self.children = []

        def probe_wdl(self, board):
            raise AssertionError("probe_root must use DTZ, not public WDL")

        def probe_dtz(self, board):
            self.children.append(board.copy(stack=False))
            return -4

        def close(self):
            pass

    def test_root_probes_capture_pawn_promotion_and_en_passant_children_without_mutation(self):
        fixtures = (
            (
                "capture",
                "4k3/8/8/8/8/3p4/3R4/4K3 w - - 0 1",
            ),
            (
                "pawn",
                "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1",
            ),
            (
                "promotion",
                "4k3/P7/8/8/8/8/8/4K3 w - - 0 1",
            ),
            (
                "en_passant",
                "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1",
            ),
        )

        manager = SyzygyManager(max_pieces=5)
        for label, fen in fixtures:
            with self.subTest(transition=label):
                reader = self.RecordingReader()
                manager.reader = reader
                position = Position(fen)
                before = position_state(position)

                move, score = manager.probe_root(position)
                self.assertIsNotNone(move)
                self.assertIsInstance(score, int)
                self.assertTrue(reader.children)
                self.assertEqual(position_state(position), before)

                if label == "capture":
                    self.assertTrue(any(
                        board.piece_at(chess.D3) == chess.Piece(chess.ROOK, chess.WHITE)
                        and board.piece_at(chess.D2) is None
                        and board.piece_at(chess.D3) is not None
                        for board in reader.children
                    ))
                elif label == "pawn":
                    self.assertTrue(any(
                        board.piece_at(chess.E3) == chess.Piece(chess.PAWN, chess.WHITE)
                        and board.piece_at(chess.E2) is None
                        for board in reader.children
                    ))
                elif label == "promotion":
                    self.assertTrue(any(
                        board.piece_at(chess.A8) is not None
                        and board.piece_at(chess.A8).color == chess.WHITE
                        and board.piece_at(chess.A8).piece_type != chess.PAWN
                        for board in reader.children
                    ))
                else:
                    self.assertTrue(any(
                        board.piece_at(chess.D6) == chess.Piece(chess.PAWN, chess.WHITE)
                        and board.piece_at(chess.D5) is None
                        for board in reader.children
                    ))


class TestGate3BUCILoop(unittest.TestCase):
    def test_terminal_root_uses_only_the_supplied_output_and_joins_worker(self):
        engine = EngineState()
        engine.own_book = False
        output, errors, default_stdout = io.StringIO(), io.StringIO(), io.StringIO()
        worker_finished = threading.Event()
        captured = []
        original_search = Searcher.search_with_pv

        def observed_search(searcher, *args, **kwargs):
            captured.append(searcher)
            try:
                return original_search(searcher, *args, **kwargs)
            finally:
                worker_finished.set()

        def commands():
            yield "position fen 7k/6Q1/6K1/8/8/8/8/8 b - - 0 1\n"
            yield "go depth 2\n"
            if not worker_finished.wait(timeout=4.0):
                raise AssertionError("terminal-root search worker did not finish")
            if not captured or not captured[0].done_event.wait(timeout=4.0):
                raise AssertionError("terminal-root UCI worker did not publish and finish")
            yield "quit\n"

        with patch("pychess_engine.uci.Searcher.search_with_pv", new=observed_search):
            with redirect_stdout(default_stdout):
                uci_loop(
                    engine,
                    input_stream=commands(),
                    output_stream=output,
                    error_stream=errors,
                )

        self.assertEqual(default_stdout.getvalue(), "")
        self.assertEqual(errors.getvalue(), "")
        lines = output.getvalue().splitlines()
        self.assertIn("bestmove 0000", lines)
        self.assertFalse(any("score cp " in line or "score mate " in line for line in lines))
        self.assertEqual(len(captured), 1)
        self.assertTrue(captured[0].done_event.is_set())
        self.assertFalse(captured[0].thread.is_alive())
        self.assertIsNone(engine.active_searcher)

    def test_failed_search_through_loop_emits_no_fake_score_and_cleans_worker(self):
        engine = EngineState()
        engine.own_book = False
        output, errors, default_stdout = io.StringIO(), io.StringIO(), io.StringIO()
        failure_seen = threading.Event()
        captured = []

        def fail_search(searcher, *args, **kwargs):
            captured.append(searcher)
            failure_seen.set()
            raise RuntimeError("gate3b injected search failure")

        def commands():
            yield "position startpos\n"
            yield "go depth 2\n"
            if not failure_seen.wait(timeout=4.0):
                raise AssertionError("injected worker failure was not reached")
            if not captured or not captured[0].done_event.wait(timeout=4.0):
                raise AssertionError("failed UCI worker did not finish its error path")
            yield "quit\n"

        with patch("pychess_engine.uci.Searcher.search_with_pv", new=fail_search):
            with redirect_stdout(default_stdout):
                uci_loop(
                    engine,
                    input_stream=commands(),
                    output_stream=output,
                    error_stream=errors,
                )

        self.assertEqual(default_stdout.getvalue(), "")
        self.assertIn("gate3b injected search failure", errors.getvalue())
        lines = output.getvalue().splitlines()
        self.assertIn("info string no evaluation is available", lines)
        self.assertIn("bestmove 0000", lines)
        self.assertFalse(any("score cp " in line or "score mate " in line for line in lines))
        self.assertEqual(len(captured), 1)
        self.assertTrue(captured[0].done_event.is_set())
        self.assertFalse(captured[0].thread.is_alive())
        self.assertIsNone(engine.active_searcher)


if __name__ == "__main__":
    unittest.main()
