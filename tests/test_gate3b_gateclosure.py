"""Focused Gate 3B regression evidence: GHI/TT, null move, Syzygy and UCI."""

import io
import threading
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from pychess_engine.constants import INF
from pychess_engine.position import Position, clone_position, move_to_uci, uci_to_move
from pychess_engine.search import SearchConfig, Searcher, minimax_reference, transposition_key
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


    def test_null_move_at_98_matches_disabled_search_and_minimax_claim_reference(self):
        # This no-pawn/no-capture position permits a real null probe at clock
        # 98. The synthetic 99 child can see an announced-move claim; compare
        # the fail-high bound with an otherwise identical search with Null
        # Move disabled, and with the unpruned reference value.
        fen = "4k3/8/8/8/8/8/3r4/4K3 b - - 98 50"
        reference_position = Position(fen)
        reference_position.evaluate = lambda: 0
        reference_score = minimax_reference(reference_position, 3, ply=1)
        self.assertEqual(reference_score, 0)

        config_base = dict(
            use_tt=False,
            use_quiesce=False,
            use_lmr=False,
            use_pvs=False,
            use_aspiration=False,
            use_killers_history=False,
        )

        class ClaimObservingSearcher(Searcher):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.null_probe_seen = False
                self.synthetic_claim_seen = False

            def negamax(self, depth, alpha, beta, ply, can_null=True):
                if ply == 2 and not can_null and self.pos.halfmove == 99:
                    self.null_probe_seen = True
                    self.synthetic_claim_seen = self.pos.has_draw_claim_option(
                        assume_nonterminal=True
                    )
                return super().negamax(depth, alpha, beta, ply, can_null)

        enabled_position = Position(fen)
        enabled_position.evaluate = lambda: 0
        enabled = ClaimObservingSearcher(
            enabled_position,
            TranspositionTable(1),
            config=SearchConfig(use_null_move=True, **config_base),
        )
        enabled_score = enabled.negamax(3, -10, -1, 1)
        self.assertTrue(enabled.null_probe_seen, "clock-98 null probe was not exercised")
        self.assertTrue(
            enabled.synthetic_claim_seen,
            "fixture must expose the announced 50-move claim in the synthetic 99 child",
        )

        disabled_position = Position(fen)
        disabled_position.evaluate = lambda: 0
        disabled = Searcher(
            disabled_position,
            TranspositionTable(1),
            config=SearchConfig(use_null_move=False, **config_base),
        )
        disabled_score = disabled.negamax(3, -10, -1, 1)

        # Both searches must establish the same fail-high fact. The reference
        # score is the exact draw value, which is above this narrow beta bound.
        beta = -1
        enabled_fail_high = enabled_score >= beta
        disabled_fail_high = disabled_score >= beta
        reference_fail_high = reference_score >= beta
        self.assertTrue(reference_fail_high)
        self.assertEqual(enabled_fail_high, disabled_fail_high)
        self.assertEqual(enabled_fail_high, reference_fail_high)
        self.assertEqual(position_state(enabled_position), position_state(Position(fen)))
        self.assertEqual(position_state(disabled_position), position_state(Position(fen)))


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


class TestGate3BGHIInteractionRegressions(unittest.TestCase):
    """Search-level GHI evidence using legal, reproducible history fixtures."""

    START_FEN = "rnb1kbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"

    def _same_board_different_search_history(self):
        # Both four-ply sequences return to the same board and rule-50 clock.
        # Only the first sequence contains the position reached by g1f3.
        first_parent = Position(self.START_FEN)
        play(first_parent, ("g1f3", "g8f6", "f3g1", "f6g8"))

        second_parent = Position(self.START_FEN)
        play(second_parent, ("b1c3", "b8c6", "c3b1", "c6b8"))

        self.assertEqual(first_parent.board, second_parent.board)
        self.assertEqual(first_parent.hash, second_parent.hash)
        self.assertEqual(first_parent.halfmove, second_parent.halfmove)

        first_child = clone_position(first_parent)
        second_child = clone_position(second_parent)
        first_move = uci_to_move(first_child, "g1f3")
        second_move = uci_to_move(second_child, "g1f3")
        self.assertIsNotNone(first_move)
        self.assertIsNotNone(second_move)
        first_child.make_move(first_move)
        second_child.make_move(second_move)

        self.assertEqual(first_child.board, second_child.board)
        self.assertEqual(first_child.hash, second_child.hash)
        self.assertEqual(first_child.halfmove, second_child.halfmove)
        return first_child, second_child

    def test_distinct_history_changes_search_result_and_blocks_foreign_tt_cutoff(self):
        repeated_path, ordinary_path = self._same_board_different_search_history()

        # The current board occurred once four plies earlier only in the first
        # history. At search ply 4 that is a path repetition; the second history
        # has the identical board and clock but no such occurrence.
        self.assertTrue(repeated_path.is_search_repetition(4))
        self.assertFalse(ordinary_path.is_search_repetition(4))
        self.assertFalse(repeated_path.is_threefold())
        self.assertFalse(ordinary_path.is_threefold())
        self.assertFalse(repeated_path.has_draw_claim_option(assume_nonterminal=True))
        self.assertFalse(ordinary_path.has_draw_claim_option(assume_nonterminal=True))

        reference_repeated = minimax_reference(repeated_path, 3, ply=4)
        reference_ordinary = minimax_reference(ordinary_path, 3, ply=4)
        self.assertEqual(reference_repeated, 0)
        self.assertLess(reference_ordinary, 0)

        exact_config = SearchConfig(
            use_tt=False,
            use_quiesce=False,
            use_null_move=False,
            use_lmr=False,
            use_pvs=False,
            use_aspiration=False,
            use_killers_history=False,
        )
        exact_repeated = Searcher(
            clone_position(repeated_path), TranspositionTable(1), config=exact_config
        ).negamax(3, -INF, INF, 4)
        exact_ordinary = Searcher(
            clone_position(ordinary_path), TranspositionTable(1), config=exact_config
        ).negamax(3, -INF, INF, 4)
        self.assertEqual(exact_repeated, reference_repeated)
        self.assertEqual(exact_ordinary, reference_ordinary)
        self.assertNotEqual(exact_repeated, exact_ordinary)

        # Seed an exact score for the other history. The real search must not
        # consume it when board, side and halfmove clock match but GHI differs.
        foreign_tt = TranspositionTable(1)
        foreign_tt.store(
            transposition_key(repeated_path, 4),
            3,
            123456,
            TT_EXACT,
            None,
            4,
        )
        self.assertNotEqual(
            transposition_key(repeated_path, 4),
            transposition_key(ordinary_path, 4),
        )
        tt_config = SearchConfig(
            use_tt=True,
            use_quiesce=False,
            use_null_move=False,
            use_lmr=False,
            use_pvs=False,
            use_aspiration=False,
            use_killers_history=False,
        )
        isolated_score = Searcher(
            clone_position(ordinary_path), foreign_tt, config=tt_config
        ).negamax(3, -INF, INF, 4)
        self.assertEqual(isolated_score, reference_ordinary)
        self.assertNotEqual(isolated_score, 123456)

    def test_pvs_and_lmr_preserve_reference_score_in_history_sensitive_node(self):
        _repeated_path, ordinary_path = self._same_board_different_search_history()
        reference = minimax_reference(ordinary_path, 3, ply=4)

        class FeatureRecordingSearcher(Searcher):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.call_stack = []
                self.pvs_narrow_calls = 0
                self.lmr_reduced_calls = 0

            def negamax(self, depth, alpha, beta, ply, can_null=True):
                parent = self.call_stack[-1] if self.call_stack else None
                if parent == (3, 4) and ply == 5:
                    if beta - alpha == 1:
                        self.pvs_narrow_calls += 1
                    if depth == 1:
                        self.lmr_reduced_calls += 1
                self.call_stack.append((depth, ply))
                try:
                    return super().negamax(depth, alpha, beta, ply, can_null)
                finally:
                    self.call_stack.pop()

        config = SearchConfig(
            use_tt=False,
            use_quiesce=False,
            use_null_move=False,
            use_lmr=True,
            use_pvs=True,
            use_aspiration=False,
            use_killers_history=False,
        )
        searcher = FeatureRecordingSearcher(
            clone_position(ordinary_path), TranspositionTable(1),
            config=config, movetime=30.0,
        )
        score = searcher.negamax(3, -INF, INF, 4)
        self.assertEqual(score, reference)
        self.assertGreater(searcher.pvs_narrow_calls, 0, "PVS null-window search was not exercised")
        self.assertGreater(searcher.lmr_reduced_calls, 0, "LMR reduced-depth search was not exercised")

    def test_null_move_interacts_with_history_without_a_false_fail_high(self):
        repeated_path, ordinary_path = self._same_board_different_search_history()
        beta = -2000
        alpha = beta - 1
        reference = minimax_reference(ordinary_path, 3, ply=4)
        self.assertGreater(reference, beta, "fixture must be a genuine fail-high for the chosen window")

        class NullProbeRecordingSearcher(Searcher):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.null_probe_calls = 0

            def negamax(self, depth, alpha, beta, ply, can_null=True):
                if not can_null:
                    self.null_probe_calls += 1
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
        repeated_searcher = NullProbeRecordingSearcher(
            clone_position(repeated_path), TranspositionTable(1),
            config=config, movetime=30.0,
        )
        repeated_score = repeated_searcher.negamax(3, alpha, beta, 4)
        self.assertEqual(repeated_score, 0)
        self.assertEqual(
            repeated_searcher.null_probe_calls, 0,
            "a path repetition must be resolved before a synthetic null probe",
        )

        ordinary_searcher = NullProbeRecordingSearcher(
            clone_position(ordinary_path), TranspositionTable(1),
            config=config, movetime=30.0,
        )
        ordinary_score = ordinary_searcher.negamax(3, alpha, beta, 4)
        self.assertGreater(ordinary_searcher.null_probe_calls, 0)
        self.assertGreaterEqual(ordinary_score, beta)
        self.assertGreater(reference, beta)


class TestGate3BMultiPVHistoryIsolation(unittest.TestCase):
    def test_multipv_scores_and_lines_do_not_leak_between_history_contexts(self):
        repeated = Position()
        play(repeated, ("g1f3", "g8f6", "f3g1", "f6g8") * 2)

        ordinary = Position()
        play(
            ordinary,
            (
                "g1f3", "g8f6", "b1c3", "b8c6",
                "f3g1", "f6g8", "c3b1", "c6b8",
            ),
        )
        repeated_child = clone_position(repeated)
        ordinary_child = clone_position(ordinary)
        repeated_child.make_move(uci_to_move(repeated_child, "g1f3"))
        ordinary_child.make_move(uci_to_move(ordinary_child, "g1f3"))

        self.assertEqual(repeated_child.board, ordinary_child.board)
        self.assertEqual(repeated_child.hash, ordinary_child.hash)
        self.assertEqual(repeated_child.halfmove, ordinary_child.halfmove)
        self.assertTrue(repeated_child.is_threefold())
        self.assertFalse(ordinary_child.is_threefold())
        self.assertNotEqual(
            transposition_key(repeated_child, 0),
            transposition_key(ordinary_child, 0),
        )

        class RecordingMultiPVSearcher(Searcher):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.completed_lines = []

            def _print_info(self, depth, pvs):
                self.completed_lines.append((depth, pvs))

        config = SearchConfig(
            use_tt=True,
            use_quiesce=False,
            use_null_move=False,
            use_lmr=True,
            use_pvs=True,
            use_aspiration=False,
            use_killers_history=False,
        )

        def run(position, table):
            before = position_state(position)
            searcher = RecordingMultiPVSearcher(
                clone_position(position),
                table,
                multipv=2,
                config=config,
                movetime=30.0,
            )
            best, pv = searcher.search_with_pv(max_depth=3, silent=False)
            self.assertIsNotNone(best)
            self.assertTrue(pv)
            self.assertTrue(searcher.completed_lines)
            depth, lines = searcher.completed_lines[-1]
            self.assertEqual(depth, 3)
            self.assertEqual(len(lines), 2)
            normalized = tuple(
                (score, tuple(move_to_uci(move) for move in line))
                for score, line in lines
            )
            self.assertNotEqual(normalized[0][1][0], normalized[1][1][0])
            for _score, line in lines:
                probe = clone_position(position)
                for move in line:
                    self.assertIn(move, probe.legal_moves())
                    probe.make_move(move)
            self.assertEqual(position_state(position), before)
            return normalized

        shared_table = TranspositionTable(4)
        run(repeated_child, shared_table)
        shared_ordinary = run(ordinary_child, shared_table)
        fresh_ordinary = run(ordinary_child, TranspositionTable(4))
        self.assertEqual(shared_ordinary, fresh_ordinary)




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


    def test_search_falls_back_to_normal_search_when_root_dtz_read_fails(self):
        class FailingReader:
            def __init__(self):
                self.dtz_calls = 0

            def probe_dtz(self, board):
                self.dtz_calls += 1
                raise OSError("injected DTZ read failure")

            def probe_wdl(self, board):
                raise OSError("injected WDL read failure")

            def close(self):
                pass

        manager = SyzygyManager(max_pieces=5)
        reader = FailingReader()
        manager.reader = reader
        position = Position("4k3/8/8/8/8/8/3R4/4K3 w - - 0 1")
        before = position_state(position)

        class FallbackRecordingSearcher(Searcher):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.normal_search_calls = 0

            def negamax(self, depth, alpha, beta, ply, can_null=True):
                self.normal_search_calls += 1
                return super().negamax(depth, alpha, beta, ply, can_null)

        config = SearchConfig(
            use_tt=False,
            use_quiesce=False,
            use_null_move=False,
            use_lmr=False,
            use_pvs=False,
            use_aspiration=False,
            use_killers_history=False,
        )
        searcher = FallbackRecordingSearcher(
            position,
            TranspositionTable(1),
            syzygy=manager,
            config=config,
            movetime=10.0,
        )
        best, pv = searcher.search_with_pv(max_depth=2, silent=True)

        self.assertGreater(reader.dtz_calls, 0, "root DTZ failure path was not exercised")
        self.assertGreater(searcher.normal_search_calls, 0, "ordinary search did not resume after DTZ failure")
        self.assertIsNotNone(best)
        self.assertIn(best, position.legal_moves())
        self.assertTrue(pv)
        self.assertEqual(pv[0], best)
        self.assertEqual(position_state(position), before)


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
