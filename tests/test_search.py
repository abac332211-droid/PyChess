import os
import tempfile
import unittest

from pychess_engine.constants import MATE_THRESHOLD
from pychess_engine.eval import load_eval_file, reset_eval_defaults
from pychess_engine.position import Position, move_to_uci, uci_to_move
from pychess_engine.search import SearchConfig, Searcher, minimax_reference
from pychess_engine.tt import TT_EXACT, TranspositionTable


class TestSearch(unittest.TestCase):
    def tearDown(self):
        reset_eval_defaults()

    def test_alpha_beta_matches_minimax_reference_including_mates(self):
        fens = [
            "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3",
            "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
            "6k1/5ppp/8/8/8/8/8/3Q2K1 w - - 0 1",
        ]
        pure_cfg = SearchConfig(
            use_tt=False,
            use_quiesce=False,
            use_null_move=False,
            use_lmr=False,
            use_pvs=False,
            use_aspiration=False,
            use_killers_history=False,
        )
        tt = TranspositionTable(1)
        for fen in fens:
            for d in (1, 2):
                ref_score = minimax_reference(Position(fen), d)
                s = Searcher(Position(fen), tt, movetime=30.0, config=pure_cfg)
                ab_score = s.negamax(d, -10**9, 10**9, 0)
                self.assertEqual(ab_score, ref_score, f"AB != Minimax at depth {d} for {fen}")

    def test_tt_does_not_override_50move_draw_at_ply_1(self):
        tt = TranspositionTable(1)
        # تخزين نتيجة غير صفرية للموضع الناتج عند halfmove == 0
        child_hm0 = Position("4k3/8/8/8/8/3R4/8/4K3 b - - 0 1")
        tt.store(child_hm0.hash, 5, 555, TT_EXACT, None, 1)

        # البحث من الأب عند halfmove == 99 بحيث يصبح halfmove == 100 عند ply == 1
        parent_hm99 = Position("4k3/8/8/8/8/8/3R4/4K3 w - - 99 50")
        mv = uci_to_move(parent_hm99, "d2d3")
        s = Searcher(parent_hm99, tt, movetime=5.0, searchmoves=[mv])
        score = s.negamax(2, -10**9, 10**9, 0)
        self.assertEqual(score, 0)

    def test_quiesce_detects_stalemate_even_when_winning_material(self):
        pos = Position("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1")
        s = Searcher(pos, TranspositionTable(1))
        self.assertEqual(s.quiesce(-10**9, 10**9, 1), 0)

    def test_quiesce_checkmate_beats_50_and_75_move_rules(self):
        for hm in (100, 150):
            pos = Position(f"6rk/5Npp/8/8/8/8/8/6K1 b - - {hm} 60")
            s = Searcher(pos, TranspositionTable(1))
            self.assertLess(s.quiesce(-10**9, 10**9, 1), -MATE_THRESHOLD)

    def test_50_and_75_move_draws_in_search(self):
        for hm in (100, 150):
            pos = Position(f"4k3/8/8/8/8/8/3R4/4K3 w - - {hm} 60")
            s = Searcher(pos, TranspositionTable(1))
            self.assertEqual(s.negamax(2, -10**9, 10**9, 0), 0)

    def test_null_move_disabled_in_kp_and_single_minor_endgames(self):
        for fen in (
            "8/8/1p1k4/1P1p4/3P4/3K4/8/8 w - - 0 1",       # K+P
            "4k3/8/8/8/8/4P3/4B3/4K3 w - - 0 1",           # K+B+P (قطعة خفيفة منفردة)
        ):
            cfg_on = SearchConfig(use_tt=False, use_null_move=True, use_lmr=False, use_pvs=False, use_aspiration=False)
            cfg_off = SearchConfig(use_tt=False, use_null_move=False, use_lmr=False, use_pvs=False, use_aspiration=False)
            s_on = Searcher(Position(fen), TranspositionTable(1), config=cfg_on)
            s_off = Searcher(Position(fen), TranspositionTable(1), config=cfg_off)
            self.assertEqual(s_on.negamax(3, -10**9, 10**9, 0), s_off.negamax(3, -10**9, 10**9, 0))
            self.assertEqual(s_on.nodes, s_off.nodes)

    def test_eval_file_updates_move_ordering_values(self):
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
            f.write("PIECE_VALUES_MG = {'P':999,'N':320,'B':330,'R':500,'Q':900,'K':20000}\n")
            f.write("PIECE_VALUES_EG = {'P':120,'N':310,'B':340,'R':550,'Q':950,'K':20000}\n")
            f.write("PST_MG = {p: [0]*64 for p in 'PNBRQK'}\n")
            f.write("PST_EG = {p: [0]*64 for p in 'PNBRQK'}\n")
            path = f.name
        try:
            self.assertTrue(load_eval_file(path))
            pos = Position("4k3/8/8/3p4/4P3/8/8/4K3 w - - 0 1")
            mv = uci_to_move(pos, "e4d5")
            s = Searcher(pos, TranspositionTable(1))
            self.assertEqual(s._score_move(mv, 0, None), 800000 + 99 * 999)
        finally:
            os.remove(path)

    def test_finds_mate_in_one_and_go_mate_limit(self):
        pos = Position("6k1/5ppp/8/8/8/8/8/3Q2K1 w - - 0 1")
        s = Searcher(pos, TranspositionTable(1), movetime=5.0, mate_limit=1)
        best = s.search(max_depth=10, silent=True)
        self.assertEqual(move_to_uci(best), "d1d8")

    def test_exact_node_limit(self):
        pos = Position()
        s = Searcher(pos, TranspositionTable(1), movetime=10.0, node_limit=100)
        best = s.search(max_depth=10, silent=True)
        self.assertIsNotNone(best)
        self.assertEqual(s.nodes, 100)

    def test_searchmoves_restricts_root_and_does_not_poison_tt(self):
        fen = "6k1/5ppp/8/8/8/8/8/3Q2K1 w - - 0 1"
        tt = TranspositionTable(2)
        pos1 = Position(fen)
        allowed = [uci_to_move(pos1, "g1h1")]
        s1 = Searcher(pos1, tt, movetime=5.0, searchmoves=allowed)
        self.assertEqual(move_to_uci(s1.search(max_depth=2, silent=True)), "g1h1")

        pos2 = Position(fen)
        s2 = Searcher(pos2, tt, movetime=5.0)
        self.assertEqual(move_to_uci(s2.search(max_depth=2, silent=True)), "d1d8")

    def test_multipv_preserves_best_pv_and_ponder_move(self):
        fen = "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 3 3"
        tt = TranspositionTable(2)
        pos = Position(fen)
        s = Searcher(pos, tt, movetime=10.0, multipv=2)
        best, best_pv = s.search_with_pv(max_depth=2, silent=True)
        self.assertIsNotNone(best)
        self.assertGreaterEqual(len(best_pv), 2)
        self.assertEqual(best_pv[0], best)
        self.assertEqual(tt.get_move(pos.hash), best)
        pos.make_move(best_pv[0])
        self.assertIn(best_pv[1], pos.legal_moves())
