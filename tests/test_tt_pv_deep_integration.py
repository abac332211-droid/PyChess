"""Deep integration coverage for trusted TT principal variations."""

import unittest
from unittest.mock import patch

from pychess_engine.position import Position, clone_position, uci_to_move
from pychess_engine.search import SearchConfig, Searcher, transposition_key
from pychess_engine.tt import TT_EXACT, TranspositionTable


class RecordingSearcher(Searcher):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.published_iterations = []

    def _print_info(self, depth, pvs):
        self.published_iterations.append(
            (depth, [(score, list(pv)) for score, pv in pvs])
        )


class AspirationRecordingSearcher(RecordingSearcher):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.aspiration_depths = []

    def _aspiration(self, depth):
        self.aspiration_depths.append(depth)
        return super()._aspiration(depth)


class TestTTPVDeepIntegration(unittest.TestCase):
    def test_extract_pv_stops_before_revisiting_root_hash(self):
        root = Position()
        line_position = clone_position(root)
        tt = TranspositionTable(1)
        cycle_tokens = ("g1f3", "g8f6", "f3g1", "f6g8")
        cycle_moves = []

        # Seed a complete, legal four-ply loop and a valid-looking continuation
        # after it. Extraction must stop at the repeated root hash before
        # consulting that final entry.
        for index, token in enumerate(cycle_tokens):
            move = uci_to_move(line_position, token)
            self.assertIsNotNone(move, token)
            cycle_moves.append(move)
            line_position.make_move(move)

            next_token = (
                cycle_tokens[index + 1]
                if index + 1 < len(cycle_tokens)
                else "e2e4"
            )
            next_move = uci_to_move(line_position, next_token)
            self.assertIsNotNone(next_move, next_token)
            ply = index + 1
            tt.store(
                transposition_key(line_position, ply),
                5 - ply,
                0,
                TT_EXACT,
                next_move,
                ply,
            )

        self.assertEqual(line_position.hash, root.hash)
        self.assertIsNone(line_position.automatic_draw_status())

        pv = Searcher(root, tt).extract_pv(
            first_move=cycle_moves[0], depth=5
        )

        self.assertEqual(
            pv,
            cycle_moves,
            "PV extraction must terminate on a repeated position hash",
        )

    def test_multipv_depth_four_runs_aspiration_with_real_tt_pv_extraction(self):
        root = Position("4k3/8/8/8/8/8/R7/4K3 w - - 0 1")
        tt = TranspositionTable(1)
        config = SearchConfig(
            use_tt=True,
            use_quiesce=False,
            use_null_move=False,
            use_lmr=False,
            use_pvs=True,
            use_aspiration=True,
            use_killers_history=False,
        )
        searcher = AspirationRecordingSearcher(
            root, tt, movetime=10.0, multipv=2, config=config
        )

        best, best_pv = searcher.search_with_pv(max_depth=4, silent=False)

        self.assertIn(
            4,
            searcher.aspiration_depths,
            "MultiPV's first line at depth 4 must pass through aspiration",
        )
        depth_four = [
            lines for depth, lines in searcher.published_iterations
            if depth == 4
        ]
        self.assertEqual(len(depth_four), 1)
        lines = depth_four[0]
        self.assertEqual(len(lines), 2)
        self.assertNotEqual(lines[0][1][0], lines[1][1][0])
        self.assertEqual(best, lines[0][1][0])
        self.assertEqual(best_pv, lines[0][1])

        for _score, pv in lines:
            self.assertTrue(pv)
            position = clone_position(root)
            for move in pv:
                self.assertIn(
                    move,
                    position.legal_moves(),
                    "Every published PV continuation must be legal",
                )
                position.make_move(move)

    def test_real_stop_during_pv_extraction_keeps_last_complete_multipv_depth(self):
        root = Position()
        tt = TranspositionTable(1)
        config = SearchConfig(
            use_tt=True,
            use_quiesce=False,
            use_null_move=False,
            use_lmr=False,
            use_pvs=False,
            use_aspiration=False,
            use_killers_history=False,
        )
        searcher = RecordingSearcher(
            root, tt, movetime=10.0, multipv=2, config=config
        )
        original_get_pv_move = tt.get_pv_move
        pv_reads = []
        pv_read_results = []

        def stop_after_first_real_pv_read(key, required_depth=0):
            result = original_get_pv_move(key, required_depth=required_depth)
            pv_reads.append((key, required_depth))
            pv_read_results.append(result)
            if len(pv_reads) == 1:
                # This is the production request_stop path. The next real
                # negamax tick observes it and aborts the incomplete depth.
                searcher.request_stop()
            return result

        with patch.object(
            tt, "get_pv_move", side_effect=stop_after_first_real_pv_read
        ):
            best, best_pv = searcher.search_with_pv(
                max_depth=4, silent=False
            )

        self.assertTrue(searcher.stop)
        self.assertEqual(len(pv_reads), 1)
        self.assertIsNotNone(
            pv_read_results[0],
            "The interrupted search must have read a real TT PV continuation",
        )
        self.assertEqual(
            [depth for depth, _lines in searcher.published_iterations],
            [1],
            "The incomplete depth-2 MultiPV group must not be published",
        )

        completed_lines = searcher.published_iterations[0][1]
        self.assertEqual(len(completed_lines), 2)
        self.assertEqual(best, completed_lines[0][1][0])
        self.assertEqual(best_pv, completed_lines[0][1])

        for _score, pv in completed_lines:
            self.assertTrue(pv)
            self.assertIn(pv[0], root.legal_moves())


if __name__ == "__main__":
    unittest.main()
