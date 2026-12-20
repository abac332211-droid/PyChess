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


if __name__ == "__main__":
    unittest.main()
