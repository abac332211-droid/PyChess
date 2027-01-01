"""MultiPV protocol and effective-root boundary tests for Issue #105."""

import unittest

from pychess_engine.position import Position
from pychess_engine.search import SearchConfig, Searcher
from pychess_engine.tt import TranspositionTable
from pychess_engine.uci import EngineState, handle_setoption


class CapturingSearcher(Searcher):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.published_iterations = []

    def _print_info(self, depth, pvs):
        self.published_iterations.append(
            (depth, [(score, list(pv)) for score, pv in pvs])
        )


class TestIssue105MultiPVBoundaries(unittest.TestCase):
    def test_uci_option_clamps_multipv_to_supported_range(self):
        engine = EngineState()

        for value, expected in ((0, 1), (1, 1), (64, 64), (65, 64), (-5, 1)):
            with self.subTest(value=value):
                handle_setoption(
                    engine,
                    f"setoption name MultiPV value {value}".split(),
                )
                self.assertEqual(engine.multipv, expected)

    def test_search_publishes_one_or_all_legal_root_lines_at_boundaries(self):
        config = SearchConfig(
            use_tt=False,
            use_quiesce=False,
            use_null_move=False,
            use_lmr=False,
            use_pvs=False,
            use_aspiration=False,
            use_killers_history=False,
        )

        for requested in (1, 64):
            with self.subTest(requested=requested):
                root = Position()
                legal_root = root.legal_moves()
                searcher = CapturingSearcher(
                    root,
                    TranspositionTable(1),
                    multipv=requested,
                    config=config,
                )

                best, best_pv = searcher.search_with_pv(max_depth=1, silent=False)

                self.assertEqual(len(searcher.published_iterations), 1)
                depth, lines = searcher.published_iterations[0]
                self.assertEqual(depth, 1)
                expected = min(requested, len(legal_root))
                self.assertEqual(len(lines), expected)

                roots = [pv[0] for _score, pv in lines]
                self.assertEqual(len(set(roots)), expected)
                self.assertTrue(set(roots).issubset(set(legal_root)))
                scores = [score for score, _pv in lines]
                self.assertEqual(scores, sorted(scores, reverse=True))
                self.assertEqual(best, roots[0])
                self.assertEqual(best_pv, lines[0][1])
                self.assertTrue(all(pv == [pv[0]] for _score, pv in lines))


if __name__ == "__main__":
    unittest.main()
