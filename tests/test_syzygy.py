import io
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from pychess_engine.constants import MATE, MATE_THRESHOLD, TABLEBASE_WIN_SCORE
from pychess_engine.position import Position, move_to_uci, uci_to_move
from pychess_engine.syzygy import SYZYGY_AVAILABLE, SyzygyManager
from pychess_engine.search import Searcher
from pychess_engine.tt import TranspositionTable

try:
    import chess
except ImportError:
    chess = None


class _FakeReader:
    def __init__(self, wdl_fn=None, dtz_fn=None):
        self._wdl = wdl_fn or (lambda board: 0)
        self._dtz = dtz_fn or (lambda board: -4)

    def probe_wdl(self, board):
        return self._wdl(board)

    def probe_dtz(self, board):
        return self._dtz(board)

    def close(self):
        pass


@unittest.skipUnless(SYZYGY_AVAILABLE, "python-chess not installed")
class TestSyzygy(unittest.TestCase):
    def test_wdl_leaf_only_calls_wdl_when_halfmove_clock_is_zero(self):
        mgr = SyzygyManager()
        calls = []
        mgr.reader = _FakeReader(lambda board: calls.append(board.halfmove_clock) or 0)
        invalid = Position("4k3/8/8/8/8/8/3R4/4K3 w - - 1 1")
        self.assertIsNone(mgr.probe_wdl_leaf(invalid))
        self.assertEqual(calls, [])
        valid = Position("4k3/8/8/8/8/8/4P3/4K3 w - - 0 1")
        self.assertEqual(mgr.probe_wdl_leaf(valid), 0)
        self.assertEqual(calls, [0])

    def test_all_wdl_classes_leaf(self):
        mgr = SyzygyManager()
        pos = Position("4k3/8/8/8/8/8/4P3/4K3 w - - 0 1")
        mgr.reader = _FakeReader(lambda board: 2, lambda board: 6)
        self.assertEqual(mgr.probe_wdl_leaf(pos), TABLEBASE_WIN_SCORE - 6)
        mgr.reader = _FakeReader(lambda board: -2, lambda board: -6)
        self.assertEqual(mgr.probe_wdl_leaf(pos), -(TABLEBASE_WIN_SCORE - 6))
        for wdl in (1, 0, -1):
            mgr.reader = _FakeReader(lambda board, w=wdl: w, lambda board: 0)
            self.assertEqual(mgr.probe_wdl_leaf(pos), 0)

    def test_root_uses_dtz_only_and_propagates_real_dtz_failure(self):
        mgr = SyzygyManager()
        calls = {"n": 0}

        def dtz_fails(board):
            calls["n"] += 1
            if calls["n"] == 2:
                raise KeyError("missing .rtbz")
            return -4

        mgr.reader = _FakeReader(lambda board: (_ for _ in ()).throw(
            AssertionError("root must not call public probe_wdl")
        ), dtz_fails)
        pos = Position("4k3/8/8/8/8/8/3R4/4K3 w - - 0 1")
        self.assertEqual(mgr.probe_root(pos), (None, None))
        self.assertEqual(calls["n"], 2)

    def test_root_maps_dtz_sign_and_fifty_move_distance(self):
        fen = "4k3/8/8/8/8/8/3R4/4K3 w - - {} 50"
        mgr = SyzygyManager()
        mgr.reader = _FakeReader(dtz_fn=lambda board: -4)
        move, score = mgr.probe_root(Position(fen.format(90)))
        self.assertIsNotNone(move)
        self.assertEqual(score, TABLEBASE_WIN_SCORE - 4)

        # Child halfmove clock is 97; a four-ply zeroing distance crosses 100.
        move, score = mgr.probe_root(Position(fen.format(96)))
        self.assertIsNotNone(move)
        self.assertEqual(score, 0)

        # At 98, after a candidate quiet move, the child clock is 99 and
        # the child side can claim by announcing a further quiet move.
        move, score = mgr.probe_root(Position(fen.format(98)))
        self.assertIsNotNone(move)
        self.assertEqual(score, 0)

        # At 99 the root player can already claim by announcing a quiet move.
        self.assertEqual(mgr.probe_root(Position(fen.format(99))), (None, None))

        mgr.reader = _FakeReader(dtz_fn=lambda board: 4)
        move, score = mgr.probe_root(Position(fen.format(90)))
        self.assertIsNotNone(move)
        self.assertEqual(score, -(TABLEBASE_WIN_SCORE - 4))

    def test_tablebase_win_is_reported_as_centipawns_not_mate(self):
        manager = SyzygyManager(max_pieces=5)
        manager.reader = _FakeReader(dtz_fn=lambda board: -4)
        pos = Position("4k3/8/8/8/8/8/3R4/4K3 w - - 0 1")
        output = io.StringIO()
        searcher = Searcher(
            pos, TranspositionTable(1), syzygy=manager, output_stream=output
        )
        best, pv = searcher.search_with_pv(2, silent=False)
        self.assertIsNotNone(best)
        self.assertTrue(pv)
        self.assertIn("score cp ", output.getvalue())
        self.assertNotIn("score mate ", output.getvalue())

    def test_root_skips_tablebase_when_automatic_draw_is_already_terminal(self):
        mgr = SyzygyManager()
        calls = []
        mgr.reader = _FakeReader(dtz_fn=lambda board: calls.append(board.fen()) or -4)

        fivefold = Position()
        cycle = ("g1f3", "g8f6", "f3g1", "f6g8")
        for token in cycle * 4:
            fivefold.make_move(uci_to_move(fivefold, token))
        seventyfive = Position("4k3/8/8/8/8/8/3R4/4K3 w - - 150 80")
        dead = Position("8/8/8/4k3/8/4K3/8/8 w - - 0 1")

        for pos in (fivefold, seventyfive, dead):
            with self.subTest(status=pos.automatic_draw_status()):
                self.assertEqual(mgr.probe_root(pos), (None, None))
        self.assertEqual(calls, [])

    def test_root_skips_tablebase_when_threefold_claim_exists(self):
        mgr = SyzygyManager()
        calls = []
        mgr.reader = _FakeReader(dtz_fn=lambda board: calls.append(board.fen()) or -4)
        pos = Position()
        cycle = ("g1f3", "g8f6", "f3g1", "f6g8")
        for token in cycle * 2:
            pos.make_move(uci_to_move(pos, token))
        self.assertTrue(pos.is_threefold())
        self.assertEqual(mgr.probe_root(pos), (None, None))
        self.assertEqual(calls, [])

    def test_root_checkmate_precedes_tablebase_draw_scores(self):
        mgr = SyzygyManager(max_pieces=8)
        mgr.reader = _FakeReader(dtz_fn=lambda board: 0)
        pos = Position("6k1/5ppp/8/8/8/8/8/3Q2K1 w - - 98 60")
        move, score = mgr.probe_root(pos)
        self.assertIsNotNone(move)
        self.assertEqual(move_to_uci(move), "d1d8")
        self.assertEqual(score, MATE - 1)

    def test_failed_path_replacement_preserves_working_reader(self):
        mgr = SyzygyManager()
        existing = MagicMock()
        mgr.reader = existing
        mgr.path = "working-tablebase"
        with patch("pychess_engine.syzygy.chess.syzygy.open_tablebase", side_effect=OSError("bad path")):
            self.assertFalse(mgr.set_path("missing-tablebase"))
        self.assertIs(mgr.reader, existing)
        self.assertEqual(mgr.path, "working-tablebase")
        existing.close.assert_not_called()

    def test_successful_path_replacement_opens_before_closing_old_reader(self):
        mgr = SyzygyManager()
        existing, replacement = MagicMock(), MagicMock()
        mgr.reader = existing
        mgr.path = "old-tablebase"
        with patch("pychess_engine.syzygy.chess.syzygy.open_tablebase", return_value=replacement) as opener:
            self.assertTrue(mgr.set_path("new-tablebase"))
        opener.assert_called_once_with("new-tablebase")
        self.assertIs(mgr.reader, replacement)
        self.assertEqual(mgr.path, "new-tablebase")
        existing.close.assert_called_once_with()

    def test_clearing_path_detaches_and_closes_existing_reader(self):
        mgr = SyzygyManager()
        existing = MagicMock()
        mgr.reader = existing
        mgr.path = "working-tablebase"
        self.assertTrue(mgr.set_path("<EMPTY>"))
        self.assertIsNone(mgr.reader)
        self.assertIsNone(mgr.path)
        existing.close.assert_called_once_with()

    def test_leaf_probe_honors_stop_after_blocking_wdl_read(self):
        entered, release, dtz_called = threading.Event(), threading.Event(), threading.Event()

        class BlockingReader:
            def probe_wdl(self, board):
                entered.set()
                release.wait(timeout=3.0)
                return 2

            def probe_dtz(self, board):
                dtz_called.set()
                return 4

            def close(self):
                pass

        mgr = SyzygyManager()
        mgr.reader = BlockingReader()
        stop = threading.Event()
        result = {}
        worker = threading.Thread(target=lambda: result.setdefault(
            "score",
            mgr.probe_wdl_leaf(
                Position("4k3/8/8/8/8/8/3R4/4K3 w - - 0 1"),
                stop_check=stop.is_set,
            ),
        ))
        worker.start()
        self.assertTrue(entered.wait(timeout=2.0))
        stop.set()
        release.set()
        worker.join(timeout=2.0)
        self.assertFalse(worker.is_alive())
        self.assertIsNone(result["score"])
        self.assertFalse(dtz_called.is_set())

    def test_root_probe_honors_stop_after_blocking_dtz_read(self):
        entered, release = threading.Event(), threading.Event()

        class BlockingReader:
            def probe_wdl(self, board):
                raise AssertionError("probe_root must not call probe_wdl")

            def probe_dtz(self, board):
                entered.set()
                release.wait(timeout=3.0)
                return -4

            def close(self):
                pass

        mgr = SyzygyManager()
        mgr.reader = BlockingReader()
        stop = threading.Event()
        result = {}
        pos = Position("4k3/8/8/8/8/8/3R4/4K3 w - - 0 1")
        worker = threading.Thread(target=lambda: result.setdefault(
            "score", mgr.probe_root(pos, stop_check=stop.is_set)
        ))
        worker.start()
        self.assertTrue(entered.wait(timeout=2.0))
        stop.set()
        release.set()
        worker.join(timeout=2.0)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result["score"], (None, None))


    def test_root_probe_selects_rule50_safe_promotion_from_synthetic_five_piece_vector(self):
        fen = "4K1k1/1N1P4/8/8/8/1q6/8/8 w - - 0 1"

        # Synthetic DTZ vector for exercising probe_root's Rule-50 conversion.
        # It is NOT a transcription of the complete Lichess response: the
        # raw service payload and SHA-256 were not retained. Lichess's own
        # lila-tablebase/test.py independently confirms this exact root FEN
        # is blessed-loss and that d7d8n is the first move (cursed-win), with
        # Na5 (b7a5) second (win). That source does not publish DTZ values for
        # all ten moves. The values below are therefore test inputs only.
        # DTZ is interpreted from the child side-to-move perspective (Black).
        synthetic_dtz = {
            "d7d8n": 103,
            "b7a5": 5,
            "e8e7": 1,
            "e8d8": 1,
            "b7c5": 3,
            "b7d8": 3,
            "b7d6": 3,
            "d7d8q": 1,
            "d7d8r": 1,
            "d7d8b": 1,
        }
        expected_child_fens = {
            "b7a5": "4K1k1/3P4/8/N7/8/1q6/8/8 b - - 1 1",
            "b7c5": "4K1k1/3P4/8/2N5/8/1q6/8/8 b - - 1 1",
            "b7d6": "4K1k1/3P4/3N4/8/8/1q6/8/8 b - - 1 1",
            "b7d8": "3NK1k1/3P4/8/8/8/1q6/8/8 b - - 1 1",
            "d7d8b": "3BK1k1/1N6/8/8/8/1q6/8/8 b - - 0 1",
            "d7d8n": "3NK1k1/1N6/8/8/8/1q6/8/8 b - - 0 1",
            "d7d8q": "3QK1k1/1N6/8/8/8/1q6/8/8 b - - 0 1",
            "d7d8r": "3RK1k1/1N6/8/8/8/1q6/8/8 b - - 0 1",
            "e8d8": "3K2k1/1N1P4/8/8/8/1q6/8/8 b - - 1 1",
            "e8e7": "6k1/1N1PK3/8/8/8/1q6/8/8 b - - 1 1",
        }
        probed = {}

        def probe_synthetic_dtz(board):
            move_uci = board.peek().uci()
            self.assertIn(move_uci, synthetic_dtz)
            self.assertNotIn(move_uci, probed)
            probed[move_uci] = (
                board.fen(),
                board.halfmove_clock,
                board.fullmove_number,
            )
            return synthetic_dtz[move_uci]

        manager = SyzygyManager(max_pieces=5)
        manager.reader = _FakeReader(dtz_fn=probe_synthetic_dtz)
        pos = Position(fen, strict_fen=True)
        legal_uci = {move_to_uci(move) for move in pos.legal_moves()}
        self.assertSetEqual(legal_uci, set(synthetic_dtz))

        # With MultiPV=1, the root tablebase path must select the only
        # Rule-50 draw among nine moves that lose for the root player.
        output = io.StringIO()
        searcher = Searcher(
            pos,
            TranspositionTable(1),
            syzygy=manager,
            output_stream=output,
        )
        best, pv = searcher.search_with_pv(max_depth=1, silent=False)
        self.assertEqual(move_to_uci(best), "d7d8n")
        self.assertEqual([move_to_uci(move) for move in pv], ["d7d8n"])
        self.assertIn("pychess-root-tablebase", output.getvalue())
        self.assertIn("info depth 0 score cp 0 pv d7d8n", output.getvalue())

        # Every legal root move must have reached the synthetic reader,
        # and python-chess child FEN/counters must match the independently
        # enumerated transitions.
        self.assertEqual(set(probed), set(synthetic_dtz))
        self.assertEqual(len(probed), 10)
        for move_uci, expected_fen in expected_child_fens.items():
            with self.subTest(move=move_uci):
                self.assertEqual(probed[move_uci][0], expected_fen)
                self.assertEqual(probed[move_uci][2], 1)
                expected_halfmove = 0 if move_uci.startswith("d7d8") else 1
                self.assertEqual(probed[move_uci][1], expected_halfmove)

        # MultiPV deliberately bypasses probe_root; it must not inherit the
        # root-only DTZ decision or pretend that the Lichess ordering is its PV.
        multipv_searcher = Searcher(
            Position(fen, strict_fen=True),
            TranspositionTable(1),
            syzygy=manager,
            multipv=2,
            output_stream=io.StringIO(),
        )
        with patch.object(manager, "probe_root", wraps=manager.probe_root) as root_probe:
            multipv_best, multipv_pv = multipv_searcher.search_with_pv(
                max_depth=1, silent=True
            )
        root_probe.assert_not_called()
        self.assertIsNotNone(multipv_best)
        self.assertIn(multipv_best, Position(fen, strict_fen=True).legal_moves())
        self.assertTrue(multipv_pv)


@unittest.skipUnless(SYZYGY_AVAILABLE, "python-chess not installed")
class TestRealSyzygyFixtures(unittest.TestCase):
    TABLES = Path(__file__).parent / "data" / "syzygy"

    def setUp(self):
        self.manager = SyzygyManager(max_pieces=3)
        self.assertTrue(self.manager.set_path(str(self.TABLES)), "real test tablebase failed to open")

    def tearDown(self):
        self.manager.set_path("<empty>")

    def test_real_rtbw_and_rtbz_files_exist_for_pawnless_and_pawn_tables(self):
        for name in ("KQvK.rtbw", "KQvK.rtbz", "KPvK.rtbw", "KPvK.rtbz"):
            with self.subTest(name=name):
                self.assertGreater((self.TABLES / name).stat().st_size, 100)

    def test_real_rtbw_leaf_probe_after_zeroing_move(self):
        pos = Position("8/8/8/8/8/4k3/8/4KQ2 w - - 0 1")
        score = self.manager.probe_wdl_leaf(pos)
        self.assertIsInstance(score, int)

    def test_real_rtbz_root_probe_after_quiet_move_never_calls_public_wdl(self):
        # The nonzero halfmove clock deliberately violates probe_wdl's public
        # precondition. probe_root must still work through probe_dtz/RTBZ.
        pos = Position("8/8/8/8/8/4k3/8/4KQ2 w - - 12 1")
        with patch.object(
            self.manager.reader,
            "probe_wdl",
            side_effect=AssertionError("probe_wdl not valid after a quiet move"),
        ):
            move, score = self.manager.probe_root(pos)
        self.assertIsNotNone(move)
        self.assertIsInstance(score, int)

    def test_real_pawn_rtbw_rtbz_pair_is_loaded(self):
        pos = Position("4k3/8/8/8/8/8/4P3/4K3 w - - 0 1")
        self.assertIsInstance(self.manager.probe_wdl_leaf(pos), int)


    def test_real_root_probe_returns_the_only_legal_kqvk_move(self):
        fen = "k7/8/2K5/Q7/8/8/8/8 b - - 0 1"
        pos = Position(fen, strict_fen=True)
        legal = pos.legal_moves()
        self.assertEqual([move_to_uci(move) for move in legal], ["a8b8"])

        move, score = self.manager.probe_root(pos)
        self.assertIsNotNone(move)
        self.assertEqual(move_to_uci(move), "a8b8")
        self.assertIsInstance(score, int)
        self.assertLess(score, 0)  # Black is losing in this genuine KQvK position.

        output = io.StringIO()
        searcher = Searcher(
            Position(fen, strict_fen=True),
            TranspositionTable(1),
            syzygy=self.manager,
            output_stream=output,
        )
        best, pv = searcher.search_with_pv(max_depth=2, silent=False)
        self.assertEqual(move_to_uci(best), "a8b8")
        self.assertEqual([move_to_uci(item) for item in pv], ["a8b8"])
        self.assertIn("pychess-root-tablebase", output.getvalue())
        self.assertIn("info depth 0 score cp ", output.getvalue())

    def test_real_multipv_bypasses_root_probe_but_uses_leaf_wdl(self):
        fen = "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1"
        pos = Position(fen, strict_fen=True)
        with patch.object(self.manager, "probe_root", wraps=self.manager.probe_root) as root_probe:
            with patch.object(self.manager, "probe_wdl_leaf", wraps=self.manager.probe_wdl_leaf) as leaf_probe:
                searcher = Searcher(
                    pos,
                    TranspositionTable(1),
                    syzygy=self.manager,
                    multipv=2,
                )
                best, pv = searcher.search_with_pv(max_depth=2, silent=True)
        self.assertIsNotNone(best)
        self.assertIn(best, pos.legal_moves())
        self.assertTrue(pv)
        self.assertEqual(pv[0], best)
        root_probe.assert_not_called()
        self.assertGreater(leaf_probe.call_count, 0)

    def test_missing_dtz_never_fabricates_a_mate_distance(self):
        mgr = SyzygyManager()
        def missing_dtz(board):
            raise KeyError("missing .rtbz")
        mgr.reader = _FakeReader(lambda board: 2, missing_dtz)
        pos = Position("4k3/8/8/8/8/8/4P3/4K3 w - - 0 1")
        self.assertIsNone(mgr.probe_wdl_leaf(pos))


    def test_real_rtbw_without_matching_rtbz_falls_back_without_mate_score(self):
        import shutil
        import tempfile

        with tempfile.TemporaryDirectory(prefix="pychess-rtbw-only-") as directory:
            shutil.copy2(self.TABLES / "KPvK.rtbw", Path(directory) / "KPvK.rtbw")
            manager = SyzygyManager(max_pieces=3)
            self.assertTrue(manager.set_path(directory))
            try:
                pos = Position("4k3/8/8/8/8/8/4P3/4K3 w - - 0 1")
                self.assertIsNone(manager.probe_wdl_leaf(pos))
            finally:
                manager.set_path("<empty>")


if __name__ == "__main__":
    unittest.main()
