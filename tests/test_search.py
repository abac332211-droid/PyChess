import copy
import io
import os
import random
import tempfile
import threading
from contextlib import redirect_stdout
import unittest
from unittest.mock import patch
from pychess_engine.constants import MATE, MATE_THRESHOLD, MAX_PLY
from pychess_engine import eval as eval_mod
from pychess_engine.eval import load_eval_file, reset_eval_defaults
from pychess_engine.position import (
    Position, move_to_uci, uci_to_move,
    repetition_context_reset, repetition_context_step,
)
from pychess_engine.search import SearchConfig, Searcher, minimax_reference, transposition_key, _quiescence_moves
from pychess_engine.uci import parse_position_command
from pychess_engine.tt import TT_EXACT, TranspositionTable


def _legacy_quiescence_moves_for_test(position, _already_legal):
    """Exact pre-PR #54 move selection using a plain Python function."""
    return position.legal_moves(True)


def history_context_for_test(history):
    context = repetition_context_reset(history[0])
    for position_hash in history[1:]:
        context = repetition_context_step(context, position_hash)
    return context


class TestSearch(unittest.TestCase):
    def tearDown(self):
        reset_eval_defaults()

    def test_alpha_beta_matches_minimax_reference_including_mates_and_hm100(self):
        fens = [
            "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3",
            "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
            "6k1/5ppp/8/8/8/8/8/3Q2K1 w - - 0 1",
            "4k3/8/8/3p4/4P3/8/8/4K3 w - - 100 60",
            "4k3/8/8/8/8/8/3R4/4K3 w - - 150 85",
        ]
        pure_cfg = SearchConfig(False, False, False, False, False, False, False)
        tt = TranspositionTable(1)
        for fen in fens:
            for d in (1, 2):
                ref_score = minimax_reference(Position(fen), d)
                ab_score = Searcher(Position(fen), tt, movetime=30.0, config=pure_cfg).negamax(d, -10**9, 10**9, 0)
                self.assertEqual(ab_score, ref_score, f"AB != Minimax at depth {d} for {fen}")

    def test_stalemate_with_null_move_material_returns_zero_before_tt_and_null_move(self):
        fen = "4k2q/8/8/3b4/8/8/1Rb5/K7 w - - 0 1"
        pos = Position(fen)
        self.assertTrue(pos.has_null_move_material(True))
        for use_tt in (False, True):
            tt = TranspositionTable(1)
            if use_tt:
                tt.store(transposition_key(pos), 5, -1400, TT_EXACT, None, 1)
            s = Searcher(Position(fen), tt, config=SearchConfig(use_tt=use_tt, use_null_move=True))
            self.assertEqual(s.negamax(3, -2000, -1500, 1), 0)

    def test_tt_key_includes_halfmove_clock_without_changing_repetition_hash(self):
        fen = "4k3/8/8/8/8/8/3R4/4K3 b - - {} 1"
        fresh = Position(fen.format(0))
        clocked = Position(fen.format(40))
        self.assertEqual(fresh.hash, clocked.hash)
        self.assertNotEqual(transposition_key(fresh), transposition_key(clocked))

        tt = TranspositionTable(1)
        tt.store(transposition_key(fresh), 5, 777, TT_EXACT, None, 1)
        self.assertEqual(tt.probe(transposition_key(fresh), 5, -1000, 1000, 1)[0], 777)
        self.assertEqual(tt.probe(transposition_key(clocked), 5, -1000, 1000, 1), (None, None))

    def test_tt_does_not_override_50move_draw_at_ply_1_or_hm98(self):
        tt = TranspositionTable(1)
        child_hm0 = Position("4k3/8/8/8/8/3R4/8/4K3 b - - 0 1")
        tt.store(transposition_key(child_hm0), 5, 555, TT_EXACT, None, 1)

        parent_hm99 = Position("4k3/8/8/8/8/8/3R4/4K3 w - - 99 50")
        mv = uci_to_move(parent_hm99, "d2d3")
        self.assertEqual(Searcher(parent_hm99, tt, movetime=5.0, searchmoves=[mv]).negamax(2, -10**9, 10**9, 0), 0)

        # عند halfmove == 98 بالعمق الكافي يجب ألا يقطع TT عند ply=1 بنتيجة halfmove=0
        parent_hm97 = Position("4k3/8/8/8/8/8/3R4/4K3 w - - 97 50")
        score97 = Searcher(parent_hm97, tt, movetime=5.0, searchmoves=[mv], config=SearchConfig(use_quiesce=False, use_null_move=False)).negamax(3, -10**9, 10**9, 0)
        self.assertNotEqual(score97, -555)

    def test_null_move_cannot_override_claimable_fifty_move_draw_at_halfmove99(self):
        fen = "4k3/8/8/8/8/8/3r4/4K3 b - - 99 50"

        def make_searcher(use_null_move):
            pos = Position(fen)
            pos.evaluate = lambda: 0
            config = SearchConfig(
                use_tt=False, use_quiesce=False, use_null_move=use_null_move,
                use_lmr=False, use_pvs=False, use_aspiration=False,
                use_killers_history=False,
            )
            return pos, Searcher(pos, TranspositionTable(1), config=config)

        pos, enabled = make_searcher(True)
        self.assertTrue(pos.has_draw_claim_option())
        self.assertTrue(pos.has_null_move_material(pos.turn == "w"))
        before = (
            tuple(pos.board), pos.to_fen(), pos.hash, tuple(pos.history),
            pos.rep_floor, pos.rep_context,
        )
        score_with_null = enabled.negamax(3, -10, -1, 1)
        self.assertEqual(score_with_null, 0)

        _pos_without_null, disabled = make_searcher(False)
        score_without_null = disabled.negamax(3, -10, -1, 1)
        self.assertEqual(score_without_null, 0)
        self.assertEqual(
            (
                tuple(pos.board), pos.to_fen(), pos.hash, tuple(pos.history),
                pos.rep_floor, pos.rep_context,
            ),
            before,
            "The internal 99-to-100 Null Move probe must restore all real position state",
        )

    def test_quiescence_filter_matches_capture_generator_including_special_moves(self):
        fens = (
            Position().to_fen(),
            "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1",
            "4k3/P7/8/8/8/8/8/4K3 w - - 0 1",
            "1r2k3/P7/8/8/8/8/8/4K3 w - - 0 1",
            "r1bqk2r/pppp1ppp/2n2n2/2b1p3/2B1P3/2P2N2/PP1P1PPP/RNBQK2R w KQkq - 0 1",
        )
        for fen in fens:
            with self.subTest(fen=fen):
                pos = Position(fen)
                before = (pos.to_fen(), tuple(pos.board), pos.hash, tuple(pos.history))
                legal = pos.legal_moves()
                reused = _quiescence_moves(pos, legal)
                generated = pos.legal_moves(True)
                self.assertEqual(reused, generated)
                self.assertEqual(
                    (pos.to_fen(), tuple(pos.board), pos.hash, tuple(pos.history)),
                    before,
                    "Filtering must not mutate position or history",
                )

    def test_quiescence_old_vs_new_search_scores_and_position_state(self):
        # Curated tactical, promotion, en-passant, check/evasion and quiet positions.
        fens = (
            Position().to_fen(),
            "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1",
            "4k3/P7/8/8/8/8/8/4K3 w - - 0 1",
            "1r2k3/P7/8/8/8/8/8/4K3 w - - 0 1",
            "r1bqk2r/pppp1ppp/2n2n2/2b1p3/2B1P3/2P2N2/PP1P1PPP/RNBQK2R w KQkq - 0 1",
            "4k3/8/8/8/3q4/4R3/8/4K3 b - - 0 1",
            "6k1/5ppp/8/8/8/8/5PPP/6K1 w - - 0 1",
            "4k3/8/8/8/8/4r3/4R3/4K3 w - - 0 1",
            "6rk/5Npp/8/8/8/8/8/6K1 b - - 0 1",
            "r3k2r/ppp2ppp/2n1bn2/3pp3/3PP3/2N1BN2/PPP2PPP/R3K2R w KQkq - 0 1",
        )
        windows = ((-10**9, 10**9), (-120, 120), (0, 80), (-80, 0))
        for fen in fens:
            for alpha, beta in windows:
                with self.subTest(fen=fen, alpha=alpha, beta=beta):
                    new_pos = Position(fen)
                    old_pos = Position(fen)
                    new_before = copy.deepcopy(new_pos.__dict__)
                    old_before = copy.deepcopy(old_pos.__dict__)
                    new_value = Searcher(new_pos, TranspositionTable(1)).quiesce(alpha, beta, 0)
                    with patch(
                        "pychess_engine.search._quiescence_moves",
                        side_effect=lambda position, _legal: position.legal_moves(True),
                    ):
                        old_value = Searcher(old_pos, TranspositionTable(1)).quiesce(alpha, beta, 0)
                    self.assertEqual(new_value, old_value, "Quiescence score changed")
                    self.assertEqual(new_pos.__dict__, new_before, "New path mutated position state")
                    self.assertEqual(old_pos.__dict__, old_before, "Legacy path mutated position state")

    def test_fixed_depth_search_old_vs_new_best_move_score_and_pv(self):
        fens = (
            Position().to_fen(),
            "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3",
            "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1",
            "4k3/P7/8/8/8/8/8/4K3 w - - 0 1",
            "1r2k3/P7/8/8/8/8/8/4K3 w - - 0 1",
            "4k3/8/8/8/3q4/4R3/8/4K3 b - - 0 1",
            "6k1/5ppp/8/8/8/8/5PPP/6K1 w - - 0 1",
            "4k3/8/8/8/8/4r3/4R3/4K3 w - - 0 1",
            "r3k2r/ppp2ppp/2n1bn2/3pp3/3PP3/2N1BN2/PPP2PPP/R3K2R w KQkq - 0 1",
        )
        for fen in fens:
            with self.subTest(fen=fen):
                new_pos = Position(fen)
                old_pos = Position(fen)
                new_before = copy.deepcopy(new_pos.__dict__)
                old_before = copy.deepcopy(old_pos.__dict__)
                new_search = Searcher(new_pos, TranspositionTable(2), movetime=60.0)
                old_search = Searcher(old_pos, TranspositionTable(2), movetime=60.0)
                new_best, new_pv = new_search.search_with_pv(max_depth=3, silent=True)
                with patch(
                    "pychess_engine.search._quiescence_moves",
                    side_effect=lambda position, _legal: position.legal_moves(True),
                ):
                    old_best, old_pv = old_search.search_with_pv(max_depth=3, silent=True)
                self.assertIsNotNone(new_best)
                self.assertEqual(move_to_uci(new_best), move_to_uci(old_best), "Best move changed")
                self.assertEqual(new_search.prev_score, old_search.prev_score, "Root score changed")
                self.assertEqual(
                    [move_to_uci(m) for m in new_pv],
                    [move_to_uci(m) for m in old_pv],
                    "Principal variation changed",
                )
                self.assertEqual(new_pos.__dict__, new_before, "New search failed to restore position")
                self.assertEqual(old_pos.__dict__, old_before, "Legacy search failed to restore position")

    def test_quiescence_special_and_random_positions_match_legacy(self):
        special_positions = (
            ("white-en-passant", "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1", "e5d6"),
            ("black-en-passant", "4k3/8/8/8/3pP3/8/8/4K3 b - e3 0 1", "d4e3"),
            ("white-quiet-promotion", "4k3/P7/8/8/8/8/8/4K3 w - - 0 1", "a7a8q"),
            ("white-capture-promotion", "1r2k3/P7/8/8/8/8/8/4K3 w - - 0 1", "a7b8q"),
            ("black-quiet-promotion", "4k3/8/8/8/8/8/p7/4K3 b - - 0 1", "a2a1q"),
            ("black-capture-promotion", "4k3/8/8/8/8/8/p7/1N2K3 b - - 0 1", "a2b1q"),
            ("quiet-check-evasion", "4r1k1/8/8/8/8/2B5/8/4K2R w - - 0 1", "c3e5"),
            ("capture-checker", "4r1k1/2N5/8/8/8/8/8/4K3 w - - 0 1", "c7e8"),
        )
        for name, fen, expected_move in special_positions:
            with self.subTest(special_case=name):
                pos = Position(fen, strict_fen=True)
                expected = uci_to_move(pos, expected_move)
                self.assertIsNotNone(expected, f"Expected legal move absent in {name}: {fen}")
                self.assertIn(expected, pos.legal_moves(), name)
                if name in ("quiet-check-evasion", "capture-checker"):
                    self.assertTrue(pos.in_check(), name)

        # Double-check is represented by the same attacked-king contract:
        # legal evasions must be king moves only.
        double_check_fen = "4r1k1/8/8/8/1b6/8/8/4K3 w - - 0 1"
        double_check = Position(double_check_fen, strict_fen=True)
        self.assertTrue(double_check.in_check())
        double_check_moves = double_check.legal_moves()
        self.assertTrue(double_check_moves, f"Double-check position unexpectedly has no evasion: {double_check_fen}")
        self.assertTrue(all(move[0] == 60 for move in double_check_moves), double_check_fen)

        # High branching: compare complete move identities, not only list length.
        high_branching_fen = "r3k2r/p1ppqpb1/bn2pnp1/2pP4/1p2P3/2N2N2/PPQBBPPP/R3K2R w KQkq - 0 1"
        high_branching = Position(high_branching_fen, strict_fen=True)
        self.assertGreater(len(high_branching.legal_moves()), 20)

        # Generate legal playouts only. Fixed seeds make every selected FEN reproducible.
        random_fens = []
        for seed in (54, 551, 114):
            rng = random.Random(seed)
            pos = Position()
            for ply in range(31):
                if ply in (0, 5, 10, 15, 20, 25, 30):
                    random_fens.append((seed, ply, pos.to_fen()))
                legal = pos.legal_moves()
                if not legal:
                    break
                pos.make_move(rng.choice(legal))

        cases = [(name, fen) for name, fen, _move in special_positions]
        cases.extend((("double-check", double_check_fen), ("high-branching", high_branching_fen)))
        cases.extend(
            (f"random-seed-{seed}-ply-{ply}", fen)
            for seed, ply, fen in random_fens
        )

        for name, fen in cases:
            with self.subTest(position=name, fen=fen):
                pos = Position(fen, strict_fen=True)
                before = copy.deepcopy(pos.__dict__)
                legal = pos.legal_moves()
                reused = _quiescence_moves(pos, legal)
                legacy = _legacy_quiescence_moves_for_test(pos, legal)
                self.assertEqual(
                    tuple(reused),
                    tuple(legacy),
                    f"Filtered move identities/order differ from legacy at {name}; FEN={fen}",
                )
                self.assertEqual(pos.__dict__, before, f"Move filtering mutated position; FEN={fen}")

        # Compare search scores/nodes and state restoration on deterministic random FENs.
        selected_random = random_fens[::3][:6]
        for seed, ply, fen in selected_random:
            with self.subTest(random_search_seed=seed, ply=ply, fen=fen):
                new_pos = Position(fen, strict_fen=True)
                old_pos = Position(fen, strict_fen=True)
                new_before = copy.deepcopy(new_pos.__dict__)
                old_before = copy.deepcopy(old_pos.__dict__)
                new_search = Searcher(new_pos, TranspositionTable(1), movetime=30.0)
                old_search = Searcher(old_pos, TranspositionTable(1), movetime=30.0)
                new_score = new_search.quiesce(-10**9, 10**9, 0)
                with patch(
                    "pychess_engine.search._quiescence_moves",
                    new=_legacy_quiescence_moves_for_test,
                ):
                    old_score = old_search.quiesce(-10**9, 10**9, 0)
                self.assertEqual(new_score, old_score, f"Quiescence score mismatch; FEN={fen}")
                self.assertEqual(new_search.nodes, old_search.nodes, f"Node mismatch; FEN={fen}")
                self.assertEqual(new_pos.__dict__, new_before, f"New search state leak; FEN={fen}")
                self.assertEqual(old_pos.__dict__, old_before, f"Legacy search state leak; FEN={fen}")

        # Random legal positions also get a shallow full-search comparison:
        # best move, root score, PV, and exact position restoration.
        for seed, ply, fen in selected_random[:3]:
            with self.subTest(random_full_search_seed=seed, ply=ply, fen=fen):
                new_pos = Position(fen, strict_fen=True)
                old_pos = Position(fen, strict_fen=True)
                new_before = copy.deepcopy(new_pos.__dict__)
                old_before = copy.deepcopy(old_pos.__dict__)
                new_search = Searcher(new_pos, TranspositionTable(2), movetime=30.0)
                old_search = Searcher(old_pos, TranspositionTable(2), movetime=30.0)
                new_best, new_pv = new_search.search_with_pv(max_depth=2, silent=True)
                with patch(
                    "pychess_engine.search._quiescence_moves",
                    new=_legacy_quiescence_moves_for_test,
                ):
                    old_best, old_pv = old_search.search_with_pv(max_depth=2, silent=True)
                self.assertIsNotNone(new_best, f"No new best move; FEN={fen}")
                self.assertIsNotNone(old_best, f"No legacy best move; FEN={fen}")
                self.assertEqual(move_to_uci(new_best), move_to_uci(old_best), f"Best move mismatch; FEN={fen}")
                self.assertEqual(new_search.prev_score, old_search.prev_score, f"Root score mismatch; FEN={fen}")
                self.assertEqual(
                    [move_to_uci(m) for m in new_pv],
                    [move_to_uci(m) for m in old_pv],
                    f"PV mismatch; FEN={fen}",
                )
                self.assertEqual(new_pos.__dict__, new_before, f"New full search state leak; FEN={fen}")
                self.assertEqual(old_pos.__dict__, old_before, f"Legacy full search state leak; FEN={fen}")

    def test_quiesce_stalemate_repetition_and_max_ply_in_check(self):
        self.assertEqual(Searcher(Position("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1"), TranspositionTable(1)).quiesce(-10**9, 10**9, 1), 0)

        pos_rep = Position("4k3/8/8/8/8/8/3R4/6K1 w - - 0 1")
        for u in ("d2e2", "e8f8", "e2d2", "f8e8", "d2e2"):
            pos_rep.make_move(uci_to_move(pos_rep, u))
        self.assertEqual(Searcher(pos_rep, TranspositionTable(1)).quiesce(-10**9, 10**9, ply=4), 0)

        mate_pos = Position("6rk/5Npp/8/8/8/8/8/6K1 b - - 0 1")
        self.assertEqual(Searcher(mate_pos, TranspositionTable(1)).quiesce(-10**9, 10**9, MAX_PLY - 2), -MATE + (MAX_PLY - 2))

        chk_pos = Position("4k3/8/8/8/8/8/4R3/6K1 b - - 0 1")
        val = Searcher(chk_pos, TranspositionTable(1)).quiesce(-10**9, 10**9, MAX_PLY - 2)
        self.assertGreater(val, -MATE_THRESHOLD)
        self.assertLess(val, 0)

    def test_null_move_is_disabled_near_rule_50_and_75_boundaries(self):
        for halfmove in (99, 149):
            with self.subTest(halfmove=halfmove):
                pos = Position(
                    f"4k3/8/8/8/8/8/3r4/4K3 b - - {halfmove} 50"
                )
                pos.evaluate = lambda: 0
                pos.has_draw_claim_option = lambda *args, **kwargs: False
                null_material_checks = []
                pos.has_null_move_material = (
                    lambda side: null_material_checks.append(side) or True
                )
                config = SearchConfig(
                    use_tt=False, use_quiesce=False, use_null_move=True,
                    use_lmr=False, use_pvs=False, use_aspiration=False,
                    use_killers_history=False,
                )
                searcher = Searcher(pos, TranspositionTable(1), config=config)
                searcher.negamax(3, -10, -1, 1)
                self.assertEqual(null_material_checks, [])

    def test_quiesce_checkmate_beats_50_and_75_move_rules(self):
        for hm in (100, 150):
            pos = Position(f"6rk/5Npp/8/8/8/8/8/6K1 b - - {hm} 60")
            self.assertLess(Searcher(pos, TranspositionTable(1)).quiesce(-10**9, 10**9, 1), -MATE_THRESHOLD)

    def test_root_search_prefers_winning_capture_over_claimable_50move_draw(self):
        pos = Position("7k/8/8/8/8/8/p7/1R5K b - - 100 60")
        config = SearchConfig(
            use_tt=False, use_quiesce=False, use_null_move=False,
            use_lmr=False, use_pvs=False, use_aspiration=False,
            use_killers_history=False,
        )
        searcher = Searcher(pos, TranspositionTable(1), config=config)
        best, _pv = searcher.search_with_pv(2, silent=True)
        self.assertIsNotNone(best)
        self.assertEqual(move_to_uci(best), "a2b1q")
        self.assertGreater(searcher.prev_score, 0)

    def test_internal_claimable_50move_node_searches_for_winning_capture_promotion(self):
        pos = Position("7k/8/8/8/8/8/p7/1R5K b - - 100 60")
        config = SearchConfig(
            use_tt=False, use_quiesce=False, use_null_move=False,
            use_lmr=False, use_pvs=False, use_aspiration=False,
            use_killers_history=False,
        )
        searcher = Searcher(pos, TranspositionTable(1), config=config)
        before = (pos.to_fen(), pos.hash, list(pos.history), pos.rep_floor)
        score = searcher.negamax(2, -10**9, 10**9, 1)
        self.assertGreater(score, 0)
        self.assertEqual((pos.to_fen(), pos.hash, list(pos.history), pos.rep_floor), before)

    def test_alpha_beta_matches_reference_for_internal_claimable_winning_node(self):
        pos = Position("7k/8/8/8/8/8/p7/1R5K b - - 100 60")
        config = SearchConfig(
            use_tt=False, use_quiesce=False, use_null_move=False,
            use_lmr=False, use_pvs=False, use_aspiration=False,
            use_killers_history=False,
        )
        reference = minimax_reference(Position(pos.to_fen(), strict_fen=True), 2, ply=1)
        searcher = Searcher(pos, TranspositionTable(1), config=config)
        actual = searcher.negamax(2, -10**9, 10**9, 1)
        self.assertGreater(reference, 0)
        self.assertEqual(actual, reference)

    def test_internal_claimable_50move_node_keeps_draw_floor_when_losing(self):
        pos = Position("4k3/8/8/8/8/8/3R4/4K3 b - - 100 60")
        config = SearchConfig(
            use_tt=False, use_quiesce=False, use_null_move=False,
            use_lmr=False, use_pvs=False, use_aspiration=False,
            use_killers_history=False,
        )
        searcher = Searcher(pos, TranspositionTable(1), config=config)
        self.assertEqual(searcher.negamax(2, -10**9, 10**9, 1), 0)

    def test_internal_claimable_50move_quiescence_searches_winning_capture_promotion(self):
        pos = Position("7k/8/8/8/8/8/p7/1R5K b - - 100 60")
        score = Searcher(pos, TranspositionTable(1)).quiesce(-10**9, 10**9, 1)
        self.assertGreater(score, 0)

    def test_root_losing_position_chooses_50move_draw(self):
        pos_hm100 = Position("4k3/8/8/8/8/8/3R4/4K3 b - - 100 60")
        self.assertEqual(Searcher(pos_hm100, TranspositionTable(1)).negamax(2, -10**9, 10**9, 0), 0)

    def test_announced_fifty_move_claim_is_searched_at_root_internal_and_horizon(self):
        fen = "4k3/8/8/8/8/8/3R4/4K3 b - - 99 60"
        config = SearchConfig(
            use_tt=False, use_quiesce=False, use_null_move=False,
            use_lmr=False, use_pvs=False, use_aspiration=False,
            use_killers_history=False,
        )
        pos = Position(fen)
        moves = pos.legal_moves()
        searcher = Searcher(pos, TranspositionTable(1), config=config)

        before = (
            tuple(pos.board), pos.to_fen(), pos.hash, tuple(pos.history),
            pos.rep_floor, pos.rep_context,
        )
        self.assertTrue(any(
            option["claim"] == "fifty_moves" and option["move"] is not None
            for option in pos.draw_claim_options()
        ))
        self.assertEqual(searcher._draw_claim_state(0, moves), (True, False))
        self.assertEqual(
            (
                tuple(pos.board), pos.to_fen(), pos.hash, tuple(pos.history),
                pos.rep_floor, pos.rep_context,
            ),
            before,
            "Scanning an announced claim must restore every position field",
        )

        self.assertEqual(searcher.negamax(0, -10**9, 10**9, 0), 0)
        self.assertEqual(searcher.negamax(2, -10**9, 10**9, 1), 0)
        self.assertEqual(searcher.negamax(2, -10**9, 10**9, 0), 0)

        qsearch = Searcher(
            Position(fen), TranspositionTable(1),
            config=SearchConfig(use_tt=False, use_null_move=False),
        )
        self.assertEqual(qsearch.quiesce(-10**9, 10**9, 0), 0)

    def test_announced_threefold_claim_is_detected_without_mutating_history(self):
        pos = Position()
        sequence = (
            "g1f3", "g8f6", "f3g1", "f6g8",
            "g1f3", "g8f6", "f3g1",
        )
        for token in sequence:
            move = uci_to_move(pos, token)
            self.assertIsNotNone(move, token)
            pos.make_move(move)

        announced = {"claim": "threefold_repetition", "move": "f6g8"}
        self.assertIn(announced, pos.draw_claim_options())
        config = SearchConfig(
            use_tt=False, use_quiesce=False, use_null_move=False,
            use_lmr=False, use_pvs=False, use_aspiration=False,
            use_killers_history=False,
        )
        searcher = Searcher(pos, TranspositionTable(1), config=config)
        before = (
            tuple(pos.board), pos.to_fen(), pos.hash, tuple(pos.history),
            pos.rep_floor, pos.rep_context,
        )
        claim_available, search_repetition = searcher._draw_claim_state(
            1, pos.legal_moves()
        )
        self.assertTrue(claim_available)
        self.assertFalse(search_repetition)
        self.assertEqual(
            (
                tuple(pos.board), pos.to_fen(), pos.hash, tuple(pos.history),
                pos.rep_floor, pos.rep_context,
            ),
            before,
        )

        for depth in (1, 2):
            reference = minimax_reference(pos, depth, ply=1)
            actual = Searcher(pos, TranspositionTable(1), config=config).negamax(
                depth, -10**9, 10**9, 1
            )
            self.assertEqual(actual, reference)

    def test_root_search_prefers_winning_move_over_announced_fifty_move_claim(self):
        pos = Position("7k/8/8/8/8/8/p7/1R5K b - - 99 60")
        self.assertTrue(pos.has_draw_claim_option())
        config = SearchConfig(
            use_tt=False, use_quiesce=False, use_null_move=False,
            use_lmr=False, use_pvs=False, use_aspiration=False,
            use_killers_history=False,
        )
        searcher = Searcher(pos, TranspositionTable(1), config=config)
        reference = minimax_reference(pos, 2)
        actual = searcher.negamax(2, -10**9, 10**9, 0)
        self.assertGreater(actual, 0)
        self.assertEqual(actual, reference)
        # The capturing pawn promotes on b1; queen promotion is the winning line.
        self.assertEqual(move_to_uci(searcher.best), "a2b1q")

    def test_multipv_excluded_root_move_does_not_donate_its_announced_draw_floor(self):
        # White is in check from Nf6. Quiet king evasions can announce a draw,
        # while Bxf6 is a losing capture because Rxf6 wins the bishop. Excluding
        # the quiet moves for the next MultiPV line must remove their claim floor.
        pos = Position("5r1k/8/5n2/8/4K3/2B5/8/8 w - - 99 1", strict_fen=True)
        capture = uci_to_move(pos, "c3f6")
        self.assertIsNotNone(capture)
        self.assertTrue(pos.in_check())
        claim_options = pos.draw_claim_options()
        self.assertTrue(any(
            option["claim"] == "fifty_moves" and option["move"] is not None
            for option in claim_options
        ))
        self.assertNotIn("c3f6", {option["move"] for option in claim_options})

        searcher = Searcher(
            pos, TranspositionTable(1),
            config=SearchConfig(
                use_tt=False, use_quiesce=False, use_null_move=False,
                use_lmr=False, use_pvs=False, use_aspiration=False,
                use_killers_history=False,
            ),
        )
        full_legal_moves = pos.legal_moves()
        searcher.root_excluded = set(full_legal_moves) - {capture}
        # The draw claim remains available from the complete position even
        # though the current MultiPV line is restricted to the capture.
        self.assertEqual(searcher._draw_claim_state(0, full_legal_moves), (True, False))
        score = searcher.negamax(2, -10**9, 10**9, 0)
        self.assertEqual(searcher.best, capture)
        self.assertLess(score, 0)

    def test_claim_fallback_prefers_a_quiet_move_that_preserves_the_announced_draw(self):
        fen = "5r1k/8/5n2/8/4K3/2B5/8/8 w - - 99 1"
        pos = Position(fen, strict_fen=True)
        losing_capture = uci_to_move(pos, "c3f6")
        self.assertIsNotNone(losing_capture)
        self.assertTrue(pos.in_check())
        self.assertTrue(any(
            option["claim"] == "fifty_moves" and option["move"] is not None
            for option in pos.draw_claim_options()
        ))
        searcher = Searcher(
            pos, TranspositionTable(1),
            config=SearchConfig(
                use_tt=False, use_quiesce=False, use_null_move=False,
                use_lmr=False, use_pvs=False, use_aspiration=False,
                use_killers_history=False,
            ),
            multipv=2,
        )
        best, pv = searcher.search_with_pv(max_depth=2, silent=True)
        self.assertIsNotNone(best)
        self.assertNotEqual(best, losing_capture)
        self.assertEqual(pv[0], best)
        undo = pos.make_move(best)
        try:
            self.assertEqual(pos.halfmove, 100)
            self.assertIsNone(pos.automatic_draw_status())
            self.assertTrue(pos.has_legal_move())
            self.assertTrue(pos.draw_claim_options())
        finally:
            pos.unmake_move(best, undo)

    def test_root_search_accepts_announced_fifty_move_draw_when_no_better_result(self):
        pos = Position("4k3/8/8/8/8/8/3R4/4K3 b - - 99 60")
        self.assertTrue(pos.has_draw_claim_option())
        config = SearchConfig(
            use_tt=False, use_quiesce=False, use_null_move=False,
            use_lmr=False, use_pvs=False, use_aspiration=False,
            use_killers_history=False,
        )
        reference = minimax_reference(pos, 2)
        searcher = Searcher(pos, TranspositionTable(1), config=config)
        actual = searcher.negamax(2, -10**9, 10**9, 0)
        self.assertEqual(reference, 0)
        self.assertEqual(actual, 0)

        # UCI cannot express the claim itself, but it must publish a completed
        # neutral depth and a legal fallback so the game controller can claim.
        output = io.StringIO()
        completed = Searcher(
            pos, TranspositionTable(1), config=config, output_stream=output,
        )
        best, pv = completed.search_with_pv(max_depth=2)
        self.assertIsNotNone(best)
        self.assertIn(best, pos.legal_moves())
        self.assertEqual(pv[0], best)
        self.assertIn("info depth 2 score cp 0", output.getvalue())

    def test_null_move_disabled_in_kp_and_single_minor_endgames(self):
        for fen in ("8/8/1p1k4/1P1p4/3P4/3K4/8/8 w - - 0 1", "4k3/8/8/8/8/4P3/4B3/4K3 w - - 0 1"):
            s_on = Searcher(Position(fen), TranspositionTable(1), config=SearchConfig(use_tt=False, use_null_move=True, use_lmr=False, use_pvs=False, use_aspiration=False))
            s_off = Searcher(Position(fen), TranspositionTable(1), config=SearchConfig(use_tt=False, use_null_move=False, use_lmr=False, use_pvs=False, use_aspiration=False))
            self.assertEqual(s_on.negamax(3, -10**9, 10**9, 0), s_off.negamax(3, -10**9, 10**9, 0))
            self.assertEqual(s_on.nodes, s_off.nodes)

    def test_eval_file_updates_move_ordering_values(self):
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
            f.write("PIECE_VALUES_MG = {'P':999,'N':320,'B':330,'R':500,'Q':900,'K':20000}\n")
            f.write("PIECE_VALUES_EG = {'P':120,'N':310,'B':340,'R':550,'Q':950,'K':20000}\n")
            f.write("PST_MG = {p: [0]*64 for p in 'PNBRQK'}\nPST_EG = {p: [0]*64 for p in 'PNBRQK'}\n")
            path = f.name
        try:
            self.assertTrue(load_eval_file(path))
            pos = Position("4k3/8/8/3p4/4P3/8/8/4K3 w - - 0 1")
            self.assertEqual(Searcher(pos, TranspositionTable(1))._score_move(uci_to_move(pos, "e4d5"), 0, None), 800000 + 99 * 999)
        finally:
            os.remove(path)

    def test_mate_node_limit_searchmoves_and_multipv(self):
        self.assertEqual(move_to_uci(Searcher(Position("6k1/5ppp/8/8/8/8/8/3Q2K1 w - - 0 1"), TranspositionTable(1), movetime=5.0, mate_limit=1).search(10, silent=True)), "d1d8")
        s_nodes = Searcher(Position(), TranspositionTable(1), movetime=10.0, node_limit=100)
        self.assertIsNotNone(s_nodes.search(10, silent=True))
        self.assertEqual(s_nodes.nodes, 100)

        fen_mate, tt = "6k1/5ppp/8/8/8/8/8/3Q2K1 w - - 0 1", TranspositionTable(2)
        p1 = Position(fen_mate)
        self.assertEqual(move_to_uci(Searcher(p1, tt, movetime=5.0, searchmoves=[uci_to_move(p1, "g1h1")]).search(2, silent=True)), "g1h1")
        self.assertEqual(move_to_uci(Searcher(Position(fen_mate), tt, movetime=5.0).search(2, silent=True)), "d1d8")

        fen_it = "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 3 3"
        pos_it = Position(fen_it)
        best, best_pv = Searcher(pos_it, tt, movetime=10.0, multipv=2).search_with_pv(2, silent=True)
        self.assertGreaterEqual(len(best_pv), 2)
        self.assertEqual(best_pv[0], best)
        self.assertEqual(tt.get_move(transposition_key(pos_it)), best)
        pos_it.make_move(best_pv[0])
        self.assertIn(best_pv[1], pos_it.legal_moves())

    def test_interrupted_multipv_depth_one_is_not_published_as_complete(self):
        pos = Position()

        class InterruptedSearcher(Searcher):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.calls = 0

            def negamax(self, depth, alpha, beta, ply, can_null=True):
                self.calls += 1
                candidates = [m for m in self.pos.legal_moves() if m not in self.root_excluded]
                self.best = candidates[0] if candidates else None
                if self.calls == 2:
                    self.stop = True
                return 20 - self.calls

            def extract_pv(self, max_len=20, first_move=None, depth=None):
                return [first_move] if first_move is not None else []

        searcher = InterruptedSearcher(
            pos, TranspositionTable(1), multipv=2,
            config=SearchConfig(use_aspiration=False),
        )
        output = io.StringIO()
        with redirect_stdout(output):
            best, pv = searcher.search_with_pv(1)
        self.assertEqual(best, pos.legal_moves()[0])
        self.assertEqual(pv, [best])
        self.assertEqual(output.getvalue(), "")

    def test_partial_later_multipv_depth_keeps_last_completed_group_sorted(self):
        pos = Position()

        class LaterDepthStopSearcher(Searcher):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.calls = 0

            def negamax(self, depth, alpha, beta, ply, can_null=True):
                self.calls += 1
                candidates = [m for m in self.pos.legal_moves() if m not in self.root_excluded]
                self.best = candidates[0] if candidates else None
                if self.calls == 4:
                    self.stop = True
                return (10, 30, 40, 0)[self.calls - 1]

            def extract_pv(self, max_len=20, first_move=None, depth=None):
                return [first_move] if first_move is not None else []

        searcher = LaterDepthStopSearcher(
            pos, TranspositionTable(1), multipv=2,
            config=SearchConfig(use_aspiration=False),
        )
        output = io.StringIO()
        with redirect_stdout(output):
            best, pv = searcher.search_with_pv(2)
        lines = output.getvalue().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(all(line.startswith("info depth 1 ") for line in lines))
        self.assertIn("multipv 1", lines[0])
        self.assertIn(move_to_uci(best), lines[0])
        self.assertEqual(pv, [best])
        self.assertNotEqual(best, pos.legal_moves()[0])

    def test_root_lmr_indices_are_assigned_after_excluded_moves(self):
        pos = Position()

        class RecordingSearcher(Searcher):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.root_child_depths = []

            def negamax(self, depth, alpha, beta, ply, can_null=True):
                if ply == 1:
                    self.root_child_depths.append(depth)
                return super().negamax(depth, alpha, beta, ply, can_null)

        config = SearchConfig(
            use_tt=False, use_quiesce=False, use_null_move=False,
            use_lmr=True, use_pvs=True, use_aspiration=False,
            use_killers_history=False,
        )
        searcher = RecordingSearcher(pos, TranspositionTable(1), config=config)
        searcher._score_move = lambda move, ply, tt_move: 0
        searcher.root_excluded = set(pos.legal_moves()[:3])
        searcher.negamax(3, -10**9, 10**9, 0)
        self.assertGreaterEqual(len(searcher.root_child_depths), 4)
        self.assertEqual(searcher.root_child_depths[:3], [2, 2, 2])
        self.assertEqual(searcher.root_child_depths[3], 1)

    def test_eval_file_rejects_booleans_and_bad_tables_atomically(self):
        valid_source = (
            "PIECE_VALUES_MG = {'P':999,'N':320,'B':330,'R':500,'Q':900,'K':20000}\n"
            "PIECE_VALUES_EG = {'P':120,'N':310,'B':340,'R':550,'Q':950,'K':20000}\n"
            "PST_MG = {p: [0]*64 for p in 'PNBRQK'}\n"
            "PST_EG = {p: [0]*64 for p in 'PNBRQK'}\n"
        )
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as valid:
            valid.write(valid_source)
            valid_path = valid.name
        try:
            self.assertTrue(load_eval_file(valid_path))
            snapshot = (
                eval_mod.CURRENT_VALUES_MG.copy(),
                eval_mod.CURRENT_VALUES_EG.copy(),
                {k: v[:] for k, v in eval_mod.CURRENT_PST_MG.items()},
                {k: v[:] for k, v in eval_mod.CURRENT_PST_EG.items()},
            )
        finally:
            os.remove(valid_path)

        invalid_sources = [
            valid_source.replace("'P':999", "'P':True"),
            valid_source.replace("[0]*64", "[True] + [0]*63", 1),
            valid_source.replace("[0]*64", "[0]*63", 1),
            valid_source.replace("[0]*64", "['0'] + [0]*63", 1),
        ]
        for source in invalid_sources:
            with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as bad:
                bad.write(source)
                bad_path = bad.name
            try:
                self.assertFalse(load_eval_file(bad_path))
                self.assertEqual(eval_mod.CURRENT_VALUES_MG, snapshot[0])
                self.assertEqual(eval_mod.CURRENT_VALUES_EG, snapshot[1])
                self.assertEqual(eval_mod.CURRENT_PST_MG, snapshot[2])
                self.assertEqual(eval_mod.CURRENT_PST_EG, snapshot[3])
            finally:
                os.remove(bad_path)

    def test_eval_best_evasion_leaf_keeps_neutral_value_when_reply_is_check(self):
        from unittest.mock import Mock
        from pychess_engine.search import MAX_PLY

        pos = Mock()
        pos.make_move.return_value = object()
        pos.in_check.return_value = True
        pos.has_legal_move.return_value = True
        pos.is_insufficient_material.return_value = False
        pos.is_fivefold_repetition.return_value = False
        pos.halfmove = 0
        pos.is_search_repetition.return_value = False
        pos.has_draw_claim_option.return_value = False
        pos.evaluate.side_effect = AssertionError("A checked side must not be statically evaluated at the ply cap")
        searcher = Searcher(pos, TranspositionTable(1))
        value = searcher._eval_best_evasion_leaf([(0, 1, None)], MAX_PLY - 1)
        self.assertEqual(value, 0)
        pos.unmake_move.assert_called_once()

    def test_search_stops_immediately_after_blocked_tablebase_probe(self):
        entered, release = threading.Event(), threading.Event()

        class BlockingTablebase:
            def probe_wdl_leaf(self, pos, stop_check=None):
                entered.set()
                release.wait(timeout=3.0)
                return None if stop_check is not None and stop_check() else 0

        tt = TranspositionTable(1)
        searcher = Searcher(
            Position("4k3/8/8/8/8/8/3R4/4K3 w - - 0 1"),
            tt,
            syzygy=BlockingTablebase(),
        )
        result = []
        with patch.object(tt, "probe", wraps=tt.probe) as tt_probe:
            worker = threading.Thread(
                target=lambda: result.append(searcher.negamax(1, -10**9, 10**9, 1))
            )
            worker.start()
            self.assertTrue(entered.wait(timeout=2.0))
            searcher.request_stop()
            release.set()
            worker.join(timeout=2.0)

            self.assertFalse(worker.is_alive())
            self.assertTrue(searcher.stop)
            self.assertEqual(result, [0])
            tt_probe.assert_not_called()

    def test_null_move_hash_drops_unusable_en_passant_square(self):
        from pychess_engine.constants import compute_zobrist
        from pychess_engine.position import Position, move_to_uci

        pos = Position()
        double_push = next(m for m in pos.legal_moves() if move_to_uci(m) == "e2e4")
        pos.make_move(double_push)
        self.assertEqual(pos.turn, "b")
        self.assertGreaterEqual(pos.ep, 0)

        class NullHashSearcher(Searcher):
            def negamax(self, depth, alpha, beta, ply, can_null=True):
                if not can_null:
                    self.null_hash = self.pos.hash
                    return alpha
                return super().negamax(depth, alpha, beta, ply, can_null)

        config = SearchConfig(
            use_tt=False, use_quiesce=False, use_null_move=True,
            use_lmr=False, use_pvs=True, use_aspiration=False,
            use_killers_history=False,
        )
        pos.evaluate = lambda: 100
        searcher = NullHashSearcher(pos, TranspositionTable(1), config=config)
        searcher.null_hash = None
        searcher.negamax(3, 9, 10, 1)
        self.assertIsNotNone(searcher.null_hash)
        expected = compute_zobrist(pos.board, "w", pos.castling, -1)
        self.assertEqual(searcher.null_hash, expected)


    def test_tt_key_separates_graph_history_with_identical_board_and_rule50_clock(self):
        repeated = Position()
        simple_cycle = ("g1f3", "g8f6", "f3g1", "f6g8")
        for token in simple_cycle * 2:
            repeated.make_move(uci_to_move(repeated, token))

        interleaved = Position()
        different_history = (
            "g1f3", "g8f6", "b1c3", "b8c6",
            "f3g1", "f6g8", "c3b1", "c6b8",
        )
        for token in different_history:
            interleaved.make_move(uci_to_move(interleaved, token))

        self.assertEqual(repeated.to_fen(), interleaved.to_fen())
        self.assertEqual(repeated.hash, interleaved.hash)
        self.assertEqual(repeated.halfmove, interleaved.halfmove)
        self.assertEqual(repeated.repetition_count(), 3)
        self.assertEqual(interleaved.repetition_count(), 2)
        self.assertNotEqual(transposition_key(repeated), transposition_key(interleaved))

        table = TranspositionTable(1)
        table.store(transposition_key(repeated), 6, 4321, TT_EXACT, None, 1)
        self.assertEqual(
            table.probe(transposition_key(repeated), 6, -5000, 5000, 1)[0],
            4321,
        )
        self.assertEqual(
            table.probe(transposition_key(interleaved), 6, -5000, 5000, 1),
            (None, None),
        )

    def test_extract_pv_stops_at_automatic_draw_even_if_tt_has_a_legal_continuation(self):
        pos = Position("4k3/8/8/8/8/8/8/R3K3 w - - 149 75", strict_fen=True)
        first = uci_to_move(pos, "a1a8")
        self.assertIsNotNone(first)
        undo = pos.make_move(first)
        try:
            self.assertEqual(pos.automatic_draw_status(), "seventyfive_moves")
            legal_reply = pos.legal_moves()[0]
            tt = TranspositionTable(1)
            tt.store(transposition_key(pos, 1), 1, 0, TT_EXACT, legal_reply, 1)
        finally:
            pos.unmake_move(first, undo)
        self.assertEqual(Searcher(pos, tt).extract_pv(first_move=first), [first])

    def test_uci_position_parser_rejects_moves_after_automatic_draw(self):
        fen = "4k3/8/8/8/8/8/8/R3K3 w - - 149 75"
        with self.assertRaisesRegex(ValueError, "automatic game-ending"):
            parse_position_command([
                "position", "fen", *fen.split(), "moves", "a1a8", "e8f7",
            ])

    def test_search_returns_no_move_for_automatic_root_draws(self):
        fivefold = Position()
        cycle = ("g1f3", "g8f6", "f3g1", "f6g8")
        for token in cycle * 4:
            fivefold.make_move(uci_to_move(fivefold, token))
        seventyfive = Position("4k3/8/8/8/8/8/3R4/4K3 w - - 150 80")
        dead = Position("8/8/8/4k3/8/4K3/8/8 w - - 0 1")
        for pos in (fivefold, seventyfive, dead):
            with self.subTest(status=pos.automatic_draw_status()):
                self.assertEqual(pos.automatic_draw_status() in (
                    "fivefold_repetition", "seventyfive_moves", "dead_position"
                ), True)
                self.assertEqual(
                    Searcher(pos, TranspositionTable(1)).search_with_pv(2, silent=True),
                    (None, []),
                )


    def test_tt_key_is_order_sensitive_and_search_root_boundary_sensitive(self):
        first = Position()
        first.halfmove = 4
        first.history = [0x101, 0x202, 0x303, 0x404, first.hash]
        second = Position()
        second.halfmove = 4
        second.history = [0x404, 0x303, 0x202, 0x101, second.hash]
        first.rep_context = history_context_for_test(first.history)
        second.rep_context = history_context_for_test(second.history)
        self.assertEqual(sorted(first.history[:-1]), sorted(second.history[:-1]))
        self.assertEqual(first.hash, second.hash)
        self.assertNotEqual(transposition_key(first), transposition_key(second))
        self.assertNotEqual(transposition_key(first, ply=0), transposition_key(first, ply=4))
        self.assertEqual(
            transposition_key(first, ply=4),
            transposition_key(first, ply=40),
            "ply beyond the reversible-history horizon cannot change repetition classification",
        )

    def test_zero_node_search_does_not_return_a_move_for_terminal_roots(self):
        mate = Position("6rk/5Npp/8/8/8/8/8/6K1 b - - 150 60")
        stalemate = Position("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1")
        dead = Position("8/8/8/4k3/8/4K3/8/8 w - - 0 1")
        seventyfive = Position("4k3/8/8/8/8/8/3R4/4K3 w - - 150 80")
        fivefold = Position()
        cycle = ("g1f3", "g8f6", "f3g1", "f6g8")
        for token in cycle * 4:
            fivefold.make_move(uci_to_move(fivefold, token))
        for pos in (mate, stalemate, dead, seventyfive, fivefold):
            with self.subTest(status=pos.automatic_draw_status()):
                self.assertEqual(
                    Searcher(pos, TranspositionTable(1), node_limit=0).search_with_pv(2, silent=True),
                    (None, []),
                )

        ordinary = Position()
        fallback = Searcher(ordinary, TranspositionTable(1), node_limit=0).search_with_pv(2, silent=True)
        self.assertEqual(fallback, (ordinary.legal_moves()[0], [ordinary.legal_moves()[0]]))

    def test_tt_key_separates_ordered_histories_when_search_repetition_differs(self):
        first = Position()
        second = Position()
        # Same current board, clock and multiset of prior hashes. Only the
        # distance of the previous occurrence of the current board differs.
        first.halfmove = second.halfmove = 4
        first.history = [first.hash, 0x101, 0x202, 0x303, first.hash]
        second.history = [second.hash, 0x101, 0x202, 0x303, second.hash]
        # Move the earlier matching hash from distance 4 to distance 2 while
        # retaining the multiset (the current hash occurs twice in each list).
        second.history = [0x101, 0x202, second.hash, 0x303, second.hash]
        first.rep_context = history_context_for_test(first.history)
        second.rep_context = history_context_for_test(second.history)

        self.assertEqual(first.to_fen(), second.to_fen())
        self.assertEqual(first.hash, second.hash)
        self.assertEqual(first.halfmove, second.halfmove)
        self.assertEqual(sorted(first.history[:-1]), sorted(second.history[:-1]))
        self.assertFalse(first.is_search_repetition(2))
        self.assertTrue(second.is_search_repetition(2))
        self.assertNotEqual(transposition_key(first, 2), transposition_key(second, 2))

        table = TranspositionTable(1)
        table.store(transposition_key(first, 2), 5, 2718, TT_EXACT, None, 2)
        self.assertIsNone(table.probe(transposition_key(second, 2), 5, -5000, 5000, 2)[0])

    def test_null_move_repetition_floor_excludes_the_synthetic_null_position(self):
        class NullBoundarySearcher(Searcher):
            def negamax(self, depth, alpha, beta, ply, can_null=True):
                if not can_null:
                    self.null_boundary = (self.pos.rep_floor, len(self.pos.history))
                    return 0
                return super().negamax(depth, alpha, beta, ply, can_null)

        pos = Position()
        pos.evaluate = lambda: 0
        config = SearchConfig(
            use_tt=False, use_quiesce=False, use_null_move=True,
            use_lmr=False, use_pvs=True, use_aspiration=False,
            use_killers_history=False,
        )
        searcher = NullBoundarySearcher(pos, TranspositionTable(1), config=config)
        searcher.null_boundary = None
        searcher.negamax(4, 4998, 4999, 0)
        self.assertIsNotNone(searcher.null_boundary, "test position did not enter null-move pruning")
        floor, history_len = searcher.null_boundary
        self.assertEqual(
            floor, history_len,
            "rep_floor must be one past the synthetic null hash so it cannot count as a legal repetition",
        )


    def test_recursive_search_exception_restores_position_after_real_move(self):
        class RaisingChildSearcher(Searcher):
            def negamax(self, depth, alpha, beta, ply, can_null=True):
                if ply == 1:
                    raise RuntimeError("injected child-search failure")
                return super().negamax(depth, alpha, beta, ply, can_null)

        pos = Position()
        config = SearchConfig(
            use_tt=False, use_quiesce=False, use_null_move=False,
            use_lmr=False, use_pvs=False, use_aspiration=False,
            use_killers_history=False,
        )
        searcher = RaisingChildSearcher(pos, TranspositionTable(1), config=config)
        before = (
            tuple(pos.board), pos.to_fen(), pos.hash, tuple(pos.history),
            pos.rep_floor, pos.rep_context,
        )

        with self.assertRaisesRegex(RuntimeError, "injected child-search failure"):
            searcher.negamax(1, -10**9, 10**9, 0)

        self.assertEqual(
            (
                tuple(pos.board), pos.to_fen(), pos.hash, tuple(pos.history),
                pos.rep_floor, pos.rep_context,
            ),
            before,
        )

    def test_null_move_exception_restores_position_and_repetition_context(self):
        class RaisingNullSearcher(Searcher):
            def negamax(self, depth, alpha, beta, ply, can_null=True):
                if not can_null:
                    raise RuntimeError("injected null-search failure")
                return super().negamax(depth, alpha, beta, ply, can_null)

        pos = Position("4k3/8/8/8/8/8/3R4/4K3 w - - 17 20")
        pos.evaluate = lambda: 100
        config = SearchConfig(
            use_tt=False, use_quiesce=False, use_null_move=True,
            use_lmr=False, use_pvs=False, use_aspiration=False,
            use_killers_history=False,
        )
        searcher = RaisingNullSearcher(pos, TranspositionTable(1), config=config)
        before = (
            tuple(pos.board), pos.to_fen(), pos.hash, tuple(pos.history),
            pos.rep_floor, pos.rep_context,
        )

        with self.assertRaisesRegex(RuntimeError, "injected null-search failure"):
            searcher.negamax(3, 9, 10, 1)

        self.assertEqual(
            (
                tuple(pos.board), pos.to_fen(), pos.hash, tuple(pos.history),
                pos.rep_floor, pos.rep_context,
            ),
            before,
        )



    def test_quiescence_exception_restores_position_after_capture(self):
        class RaisingQuiescenceSearcher(Searcher):
            def quiesce(self, alpha, beta, ply):
                if ply == 1:
                    raise RuntimeError("injected quiescence failure")
                return super().quiesce(alpha, beta, ply)

        pos = Position("4k3/8/8/3p4/4P3/8/8/4K3 w - - 0 1")
        searcher = RaisingQuiescenceSearcher(pos, TranspositionTable(1))
        before = (
            tuple(pos.board), pos.to_fen(), pos.hash, tuple(pos.history),
            pos.rep_floor, pos.rep_context,
        )

        with self.assertRaisesRegex(RuntimeError, "injected quiescence failure"):
            searcher.quiesce(-10**9, 10**9, 0)

        self.assertEqual(
            (
                tuple(pos.board), pos.to_fen(), pos.hash, tuple(pos.history),
                pos.rep_floor, pos.rep_context,
            ),
            before,
        )

    def test_pv_extraction_exception_restores_position_after_first_move(self):
        pos = Position()
        first_move = uci_to_move(pos, "e2e4")
        self.assertIsNotNone(first_move)
        searcher = Searcher(pos, TranspositionTable(1))
        before = (
            tuple(pos.board), pos.to_fen(), pos.hash, tuple(pos.history),
            pos.rep_floor, pos.rep_context,
        )

        with patch.object(searcher.tt, "get_pv_move", side_effect=RuntimeError("injected TT read failure")):
            with self.assertRaisesRegex(RuntimeError, "injected TT read failure"):
                searcher.extract_pv(first_move=first_move)

        self.assertEqual(
            (
                tuple(pos.board), pos.to_fen(), pos.hash, tuple(pos.history),
                pos.rep_floor, pos.rep_context,
            ),
            before,
        )


    def test_root_syzygy_probe_flushes_stdout_without_custom_stream(self):
        class RootTablebase:
            def probe_root(self, pos, stop_check=None):
                return pos.legal_moves()[0], 25

        pos = Position()
        searcher = Searcher(
            pos, TranspositionTable(1), syzygy=RootTablebase(),
            output_stream=None,
        )
        output = io.StringIO()
        with redirect_stdout(output):
            best, pv = searcher.search_with_pv(max_depth=1, silent=False)

        self.assertIsNotNone(best)
        self.assertEqual(pv, [best])
        self.assertIn("info string pychess-root-tablebase", output.getvalue())
        self.assertIn("info depth 0 score cp 25 pv ", output.getvalue())


    def test_internal_draw_claim_score_only_store_preserves_previous_tt_move(self):
        pos = Position("4k3/8/8/8/8/8/3R4/4K3 b - - 100 60")
        tt = TranspositionTable(1)
        key = transposition_key(pos, 1)
        previous_move = pos.legal_moves()[0]
        tt.store(key, 1, 18, TT_EXACT, previous_move, 1)

        config = SearchConfig(
            use_tt=True, use_quiesce=False, use_null_move=False,
            use_lmr=False, use_pvs=False, use_aspiration=False,
            use_killers_history=False,
        )
        searcher = Searcher(pos, tt, config=config)
        self.assertEqual(searcher.negamax(2, -10**9, 10**9, 1), 0)
        self.assertEqual(
            tt.get_move(key),
            previous_move,
            "A score-only draw-claim TT update erased the existing move",
        )
