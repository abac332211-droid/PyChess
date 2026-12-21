"""Integration coverage for TT move provenance across PV and MultiPV search."""
import unittest

from pychess_engine.position import Position, clone_position, uci_to_move
from pychess_engine.search import SearchConfig, Searcher, transposition_key
from pychess_engine.tt import (
    TT_EXACT, TT_LOWER, TT_UPPER, TranspositionTable,
)


class RecordingSearcher(Searcher):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.published_iterations = []

    def _print_info(self, depth, pvs):
        self.published_iterations.append((depth, pvs))


class TestTTAndPVIntegration(unittest.TestCase):
    def test_score_only_refresh_keeps_ordering_hint_but_extract_pv_stops(self):
        root = Position()
        first = uci_to_move(root, "e2e4")
        self.assertIsNotNone(first)

        child = clone_position(root)
        child.make_move(first)
        old_hint = child.legal_moves()[0]
        key = transposition_key(child, 1)

        tt = TranspositionTable(1)
        tt.store(key, 2, 25, TT_EXACT, old_hint, 1)
        tt.store(key, 3, 0, TT_EXACT, None, 1)

        self.assertEqual(tt.get_move(key), old_hint)
        self.assertIsNone(tt.get_pv_move(key, required_depth=1))
        self.assertEqual(
            Searcher(root, tt).extract_pv(first_move=first, depth=2),
            [first],
            "A retained ordering hint must not extend the current PV",
        )

    def test_multipv_lines_remain_distinct_and_legal_under_tt_bounds_and_collisions(self):
        scenarios = (
            (TT_LOWER, 5, "deep lower-bound entry"),
            (TT_UPPER, 5, "deep upper-bound entry"),
            (TT_EXACT, 0, "shallow exact entry"),
        )
        config = SearchConfig(
            use_tt=True,
            use_quiesce=False,
            use_null_move=False,
            use_lmr=False,
            use_pvs=False,
            use_aspiration=False,
            use_killers_history=False,
        )

        for flag, stored_depth, label in scenarios:
            with self.subTest(entry=label):
                root = Position()
                first_root_move = root.legal_moves()[0]
                child = clone_position(root)
                child.make_move(first_root_move)
                child_hint = child.legal_moves()[0]
                child_key = transposition_key(child, 1)

                tt = TranspositionTable(1)
                # Force every key into one slot. This deterministically exercises
                # replacement/collision behavior while the search builds two lines.
                tt.mask = 0
                tt.store(child_key, stored_depth, 0, flag, child_hint, 1)

                searcher = RecordingSearcher(
                    root, tt, multipv=2, config=config
                )
                # Keep root move order deterministic so the seeded child entry
                # is encountered before another colliding key replaces it.
                searcher._score_move = lambda move, ply, tt_move: 0
                best, best_pv = searcher.search_with_pv(
                    max_depth=2, silent=False
                )

                self.assertIsNotNone(best)
                self.assertTrue(searcher.published_iterations)
                depth, lines = searcher.published_iterations[-1]
                self.assertEqual(depth, 2)
                self.assertEqual(len(lines), 2)
                self.assertNotEqual(lines[0][1][0], lines[1][1][0])
                self.assertEqual(best, lines[0][1][0])
                self.assertEqual(best_pv, lines[0][1])

                for _score, pv in lines:
                    self.assertTrue(pv)
                    position = clone_position(root)
                    for move in pv:
                        self.assertIn(
                            move, position.legal_moves(),
                            "Every published MultiPV continuation must be legal",
                        )
                        position.make_move(move)

    def test_real_draw_claim_search_does_not_reuse_old_move_as_pv_continuation(self):
        parent = Position("4k3/8/8/8/8/8/3R4/4K3 w - - 99 60")
        first = uci_to_move(parent, "d2d3")
        self.assertIsNotNone(first)

        child = clone_position(parent)
        child.make_move(first)
        self.assertEqual(child.halfmove, 100)
        old_hint = child.legal_moves()[0]
        key = transposition_key(child, 1)

        tt = TranspositionTable(1)
        tt.store(key, 1, 18, TT_EXACT, old_hint, 1)
        config = SearchConfig(
            use_tt=True,
            use_quiesce=False,
            use_null_move=False,
            use_lmr=False,
            use_pvs=False,
            use_aspiration=False,
            use_killers_history=False,
        )

        child_searcher = Searcher(child, tt, config=config)
        self.assertEqual(
            child_searcher.negamax(2, -10**9, 10**9, 1), 0
        )

        # The real claim_available path retains the old ordering hint but
        # replaces its PV provenance with a score-only TT result.
        self.assertEqual(tt.get_move(key), old_hint)
        self.assertIsNone(tt.get_pv_move(key, required_depth=1))
        self.assertEqual(
            Searcher(parent, tt, config=config).extract_pv(
                first_move=first, depth=2
            ),
            [first],
            "A draw-claim score-only write must terminate the old PV",
        )


class TrackingTranspositionTable(TranspositionTable):
    """Count real TT traffic without changing its behavior."""

    def __init__(self, *args, **kwargs):
        self.probe_calls = 0
        self.store_calls = 0
        self.pv_move_reads = 0
        super().__init__(*args, **kwargs)

    def probe(self, h, depth, alpha, beta, ply):
        self.probe_calls += 1
        return super().probe(h, depth, alpha, beta, ply)

    def store(self, h, depth, score, flag, move, ply):
        self.store_calls += 1
        return super().store(h, depth, score, flag, move, ply)

    def get_pv_move(self, h, required_depth=0):
        self.pv_move_reads += 1
        return super().get_pv_move(h, required_depth=required_depth)


class AspirationRecordingSearcher(RecordingSearcher):
    def __init__(self, *args, **kwargs):
        self.aspiration_depths = []
        super().__init__(*args, **kwargs)

    def _aspiration(self, depth):
        self.aspiration_depths.append(depth)
        return super()._aspiration(depth)


class TestTTAndPVDeepIntegration(unittest.TestCase):
    def test_extract_pv_stops_at_depth_boundary_after_deep_prefix(self):
        root = Position()
        first = uci_to_move(root, "e2e4")
        self.assertIsNotNone(first)

        line_position = clone_position(root)
        line_position.make_move(first)
        tt = TranspositionTable(1)
        continuation = ("e7e5", "g1f3", "b8c6", "f1b5")

        # Seed five plies, including a valid fifth move. The requested depth
        # is only four, so extraction must stop at the depth boundary even
        # though a legal, exact continuation exists at ply four.
        for ply, token in enumerate(continuation, start=1):
            move = uci_to_move(line_position, token)
            self.assertIsNotNone(move, f"{token} must be legal at ply {ply}")
            tt.store(
                transposition_key(line_position, ply),
                5 - ply,
                0,
                TT_EXACT,
                move,
                ply,
            )
            line_position.make_move(move)

        pv = Searcher(root, tt).extract_pv(first_move=first, depth=4)

        self.assertEqual(
            pv,
            [
                first,
                uci_to_move(Position("rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"), "g1f3"),
                uci_to_move(Position("rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"), "g1f3"),
                uci_to_move(Position("r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3"), "f1b5"),
            ][:4],
        )
        self.assertEqual(len(pv), 4)
        self.assertEqual(root.to_fen(), Position().to_fen())

    def test_extract_pv_stops_before_following_a_repeated_position_cycle(self):
        root = Position()
        cycle = ("g1f3", "g8f6", "f3g1", "f6g8")
        moves = [uci_to_move(root, cycle[0])]
        self.assertIsNotNone(moves[0])

        line_position = clone_position(root)
        line_position.make_move(moves[0])
        tt = TranspositionTable(1)

        for ply, token in enumerate(cycle[1:], start=1):
            move = uci_to_move(line_position, token)
            self.assertIsNotNone(move, f"{token} must be legal at ply {ply + 1}")
            tt.store(
                transposition_key(line_position, ply),
                8,
                0,
                TT_EXACT,
                move,
                ply,
            )
            moves.append(move)
            line_position.make_move(move)

        self.assertEqual(line_position.hash, root.hash)
        # A further legal TT move exists at the repeated position. PV
        # extraction must stop before following it for a second time.
        extra_move = line_position.legal_moves()[0]
        tt.store(
            transposition_key(line_position, len(moves)),
            8,
            0,
            TT_EXACT,
            extra_move,
            len(moves),
        )

        before = (root.to_fen(), root.hash, tuple(root.history), root.rep_context)
        pv = Searcher(root, tt).extract_pv(first_move=moves[0], depth=8)

        self.assertEqual(pv, moves)
        self.assertEqual(
            (root.to_fen(), root.hash, tuple(root.history), root.rep_context),
            before,
        )

    def test_multipv_depth_four_uses_aspiration_with_live_tt_and_legal_distinct_lines(self):
        root = Position(
            "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 3 3"
        )
        allowed_root_moves = root.legal_moves()[:2]
        self.assertEqual(len(allowed_root_moves), 2)

        tt = TrackingTranspositionTable(1)
        config = SearchConfig(
            use_tt=True,
            use_quiesce=False,
            use_null_move=False,
            use_lmr=False,
            use_pvs=False,
            use_aspiration=True,
            use_killers_history=False,
        )
        searcher = AspirationRecordingSearcher(
            root,
            tt,
            movetime=30.0,
            multipv=2,
            config=config,
            searchmoves=allowed_root_moves,
        )

        best, best_pv = searcher.search_with_pv(max_depth=4, silent=False)

        self.assertEqual(searcher.aspiration_depths, [4])
        self.assertEqual(
            [depth for depth, _lines in searcher.published_iterations],
            [1, 2, 3, 4],
        )
        self.assertIsNotNone(best)
        self.assertTrue(best_pv)
        self.assertEqual(best_pv[0], best)
        self.assertIn(best, allowed_root_moves)
        for depth, lines in searcher.published_iterations:
            with self.subTest(depth=depth):
                self.assertEqual(len(lines), 2)
                self.assertEqual(len({pv[0] for _score, pv in lines}), 2)
                self.assertTrue(all(pv and pv[0] in allowed_root_moves for _score, pv in lines))
                for _score, pv in lines:
                    position = clone_position(root)
                    for move in pv:
                        self.assertIn(move, position.legal_moves())
                        position.make_move(move)

        self.assertGreater(tt.probe_calls, 0)
        self.assertGreater(tt.store_calls, 0)
        self.assertGreater(tt.pv_move_reads, 0)

    def test_real_stop_during_second_multipv_line_keeps_last_complete_depth(self):
        root = Position()

        class StopDuringSecondLineSearcher(RecordingSearcher):
            def __init__(self, *args, **kwargs):
                self.cancel_armed = False
                self.second_line_ticks = 0
                self.pv_extractions = 0
                super().__init__(*args, **kwargs)

            def _print_info(self, depth, pvs):
                super()._print_info(depth, pvs)
                if depth == 1:
                    self.cancel_armed = True

            def extract_pv(self, max_len=20, first_move=None, depth=None):
                self.pv_extractions += 1
                return super().extract_pv(
                    max_len=max_len,
                    first_move=first_move,
                    depth=depth,
                )

            def _tick(self):
                if self.cancel_armed and self.root_excluded:
                    self.second_line_ticks += 1
                    if self.second_line_ticks == 5:
                        self.request_stop()
                super()._tick()

        tt = TrackingTranspositionTable(1)
        searcher = StopDuringSecondLineSearcher(
            root,
            tt,
            movetime=30.0,
            multipv=2,
            config=SearchConfig(use_aspiration=False),
        )
        before = (root.to_fen(), root.hash, tuple(root.history), root.rep_context)

        best, best_pv = searcher.search_with_pv(max_depth=3, silent=False)

        self.assertTrue(searcher.stop)
        self.assertEqual(searcher.second_line_ticks, 5)
        self.assertEqual(searcher.pv_extractions, 3)
        self.assertEqual(
            [depth for depth, _lines in searcher.published_iterations],
            [1],
            "An interrupted MultiPV depth must not be published as a complete group",
        )
        self.assertEqual(len(searcher.published_iterations[0][1]), 2)
        self.assertIsNotNone(best)
        self.assertEqual(best, searcher.published_iterations[0][1][0][1][0])
        self.assertTrue(best_pv)
        self.assertEqual(best_pv[0], best)

        position = clone_position(root)
        for move in best_pv:
            self.assertIn(move, position.legal_moves())
            position.make_move(move)

        self.assertEqual(
            (root.to_fen(), root.hash, tuple(root.history), root.rep_context),
            before,
        )
        self.assertGreater(tt.probe_calls, 0)
        self.assertGreater(tt.store_calls, 0)
        self.assertGreater(tt.pv_move_reads, 0)


if __name__ == "__main__":
    unittest.main()
