import os
import tempfile
import unittest
from pychess_engine import eval as eval_mod
from pychess_engine.constants import PIECE_VALUES_MG, PIECE_VALUES_EG, PST_MG, PST_EG
from pychess_engine.uci import EngineState, handle_setoption
from pychess_engine.eval import VERIFY_FENS, load_eval_file, reset_eval_defaults, verify_tapered_eval
from pychess_engine.position import Position
from pychess_engine.tt import TT_EXACT

try:
    import chess
    HAS_CHESS = True
except ImportError:
    HAS_CHESS = False


class TestEval(unittest.TestCase):
    def tearDown(self):
        reset_eval_defaults()

    def test_passed_pawn_bonus_covers_all_advancement_bands_for_both_colours(self):
        mg = eval_mod.PASSED_PAWN_BONUS_MG_CP
        eg = eval_mod.PASSED_PAWN_BONUS_EG_CP
        for advancement in range(7):
            with self.subTest(colour="white", advancement=advancement):
                board = ["."] * 64
                board[7] = "k"
                board[63] = "K"
                board[(6 - advancement) * 8 + 3] = "P"
                self.assertEqual(
                    eval_mod._passed_pawn_bonus(board),
                    (mg[advancement], eg[advancement]),
                )
            with self.subTest(colour="black", advancement=advancement):
                board = ["."] * 64
                board[7] = "k"
                board[63] = "K"
                board[(1 + advancement) * 8 + 3] = "p"
                self.assertEqual(
                    eval_mod._passed_pawn_bonus(board),
                    (-mg[advancement], -eg[advancement]),
                )

    def test_passed_pawn_is_blocked_by_enemy_pawn_on_same_or_adjacent_file_ahead(self):
        for enemy_file in (2, 3, 4):
            with self.subTest(colour="white", enemy_file=enemy_file):
                board = ["."] * 64
                board[7] = "k"
                board[63] = "K"
                board[4 * 8 + 3] = "P"
                board[3 * 8 + enemy_file] = "p"
                self.assertEqual(eval_mod._passed_pawn_bonus(board), (0, 0))
            with self.subTest(colour="black", enemy_file=enemy_file):
                board = ["."] * 64
                board[7] = "k"
                board[63] = "K"
                board[3 * 8 + 3] = "p"
                board[4 * 8 + enemy_file] = "P"
                self.assertEqual(eval_mod._passed_pawn_bonus(board), (0, 0))

    def test_enemy_pawns_behind_do_not_block_and_edge_files_are_bounded(self):
        white_behind = ["."] * 64
        white_behind[7] = "k"
        white_behind[63] = "K"
        white_behind[4 * 8 + 3] = "P"
        white_behind[5 * 8 + 3] = "p"
        self.assertEqual(eval_mod._passed_pawn_bonus(white_behind), (-20, -39))

        black_behind = ["."] * 64
        black_behind[7] = "k"
        black_behind[63] = "K"
        black_behind[3 * 8 + 3] = "p"
        black_behind[2 * 8 + 3] = "P"
        self.assertEqual(eval_mod._passed_pawn_bonus(black_behind), (-8, -16))

        edge_white = ["."] * 64
        edge_white[7] = "k"
        edge_white[63] = "K"
        edge_white[4 * 8] = "P"
        edge_white[3 * 8 + 1] = "p"
        self.assertEqual(eval_mod._passed_pawn_bonus(edge_white), (0, 0))

        edge_black = ["."] * 64
        edge_black[7] = "k"
        edge_black[63] = "K"
        edge_black[3 * 8 + 7] = "p"
        edge_black[4 * 8 + 6] = "P"
        self.assertEqual(eval_mod._passed_pawn_bonus(edge_black), (0, 0))

    @unittest.skipUnless(HAS_CHESS, "python-chess not installed")
    def test_tapered_eval_matches_reference_across_hce_fens(self):
        for fen in VERIFY_FENS:
            with self.subTest(fen=fen):
                ok, data = verify_tapered_eval(Position, fen)
                self.assertTrue(ok, f"Eval mismatch for {fen}: {data}")

    def test_side_to_move_symmetry(self):
        self.assertEqual(
            Position("4k3/8/8/8/8/8/4P3/4K3 w - - 0 1").evaluate(),
            -Position("4k3/8/8/8/8/8/4P3/4K3 b - - 0 1").evaluate(),
        )

    def test_load_eval_file_valid_and_invalid(self):
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
            f.write("PIECE_VALUES_MG = {'P':111,'N':320,'B':330,'R':500,'Q':900,'K':20000}\n")
            f.write("PIECE_VALUES_EG = {'P':120,'N':310,'B':340,'R':550,'Q':950,'K':20000}\n")
            f.write("PST_MG = {p: [0]*64 for p in 'PNBRQK'}\nPST_EG = {p: [0]*64 for p in 'PNBRQK'}\n")
            good_path = f.name
        try:
            self.assertTrue(load_eval_file(good_path))
            self.assertEqual(Position("4k3/8/8/8/8/8/7P/4K3 w - - 0 1").evaluate(), 120)
        finally:
            os.remove(good_path)

        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
            f.write("PIECE_VALUES_MG = {'P':100}\nPIECE_VALUES_EG = {'P':120}\n")
            f.write("PST_MG = {p: [0]*64 for p in 'PNBRQK'}\nPST_EG = {p: [0]*64 for p in 'PNBRQK'}\n")
            bad_path = f.name
        try:
            self.assertFalse(load_eval_file(bad_path))
        finally:
            os.remove(bad_path)

    def test_failed_uci_evalfile_replacement_preserves_cached_scores(self):
        engine = EngineState()
        cached_key = 0xABCDEF123456
        engine.tt.store(cached_key, 1, 4321, TT_EXACT, None, 0)
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as handle:
            handle.write("PIECE_VALUES_MG = {'P': 100}\n")
            path = handle.name
        try:
            handle_setoption(engine, ["setoption", "name", "EvalFile", "value", path])
            self.assertEqual(engine.tt.probe(cached_key, 1, -5000, 5000, 0)[0], 4321)
        finally:
            os.remove(path)

    def test_eval_file_rejects_extreme_piece_values_and_pst_entries(self):
        valid = (
            "PIECE_VALUES_MG = {'P':100,'N':320,'B':330,'R':500,'Q':900,'K':20000}\n"
            "PIECE_VALUES_EG = {'P':120,'N':310,'B':340,'R':550,'Q':950,'K':20000}\n"
            "PST_MG = {p: [0]*64 for p in 'PNBRQK'}\n"
            "PST_EG = {p: [0]*64 for p in 'PNBRQK'}\n"
        )
        invalid_sources = [
            valid.replace("'P':100", "'P':1201"),
            valid.replace("[0]*64", "[201]*64", 1),
            valid.replace("'P':100", "'P':10**100"),
            valid.replace("[0]*64", "[1000000000000000000000000]*64", 1),
            valid.replace("[0]*64", "[float('inf')]*64", 1),
            valid.replace("[0]*64", "[float('nan')]*64", 1),
        ]
        snapshot = (
            eval_mod.CURRENT_VALUES_MG.copy(),
            eval_mod.CURRENT_VALUES_EG.copy(),
            {k: v[:] for k, v in eval_mod.CURRENT_PST_MG.items()},
            {k: v[:] for k, v in eval_mod.CURRENT_PST_EG.items()},
        )
        for source in invalid_sources:
            with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as handle:
                handle.write(source)
                path = handle.name
            try:
                self.assertFalse(load_eval_file(path))
                self.assertEqual(eval_mod.CURRENT_VALUES_MG, snapshot[0])
                self.assertEqual(eval_mod.CURRENT_VALUES_EG, snapshot[1])
                self.assertEqual(eval_mod.CURRENT_PST_MG, snapshot[2])
                self.assertEqual(eval_mod.CURRENT_PST_EG, snapshot[3])
            finally:
                os.remove(path)

    def test_worst_case_static_evaluation_stays_below_the_mate_band(self):
        pos = Position()
        pos.board = ["Q"] * 62 + ["K", "k"]
        old = (
            eval_mod.CURRENT_VALUES_MG,
            eval_mod.CURRENT_VALUES_EG,
            eval_mod.CURRENT_PST_MG,
            eval_mod.CURRENT_PST_EG,
        )
        try:
            eval_mod.CURRENT_VALUES_MG = {piece: eval_mod.MAX_PIECE_VALUE_CP for piece in "PNBRQK"}
            eval_mod.CURRENT_VALUES_EG = {piece: eval_mod.MAX_PIECE_VALUE_CP for piece in "PNBRQK"}
            eval_mod.CURRENT_PST_MG = {
                piece: [eval_mod.MAX_PST_VALUE_CP] * 64 for piece in "PNBRQK"
            }
            eval_mod.CURRENT_PST_EG = {
                piece: [eval_mod.MAX_PST_VALUE_CP] * 64 for piece in "PNBRQK"
            }
            score = pos.evaluate()
            self.assertLessEqual(abs(score), eval_mod.MAX_STATIC_EVAL_CP)
            self.assertLess(abs(score), 99000)

            # Bound the maximum passed-pawn term on an adversarial board.
            pos.board = ["P"] * 62 + ["K", "k"]
            passed_score = pos.evaluate()
            self.assertLessEqual(abs(passed_score), eval_mod.MAX_STATIC_EVAL_CP)
            self.assertLess(abs(passed_score), 99000)
        finally:
            (
                eval_mod.CURRENT_VALUES_MG,
                eval_mod.CURRENT_VALUES_EG,
                eval_mod.CURRENT_PST_MG,
                eval_mod.CURRENT_PST_EG,
            ) = old

    def test_evaluation_rejects_non_finite_live_table_values(self):
        original = eval_mod.CURRENT_PST_MG["P"][48]
        try:
            eval_mod.CURRENT_PST_MG["P"][48] = float("inf")
            with self.assertRaises(ValueError):
                Position().evaluate()
        finally:
            eval_mod.CURRENT_PST_MG["P"][48] = original

    def test_uci_empty_evalfile_restores_every_default_table(self):
        custom = (
            "PIECE_VALUES_MG = {'P':777,'N':777,'B':777,'R':777,'Q':777,'K':777}\n"
            "PIECE_VALUES_EG = {'P':888,'N':888,'B':888,'R':888,'Q':888,'K':888}\n"
            "PST_MG = {p: [123]*64 for p in 'PNBRQK'}\n"
            "PST_EG = {p: [-123]*64 for p in 'PNBRQK'}\n"
        )
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as handle:
            handle.write(custom)
            path = handle.name
        try:
            engine = EngineState()
            cached_key = 0x123456789ABC
            engine.tt.store(cached_key, 1, 2718, TT_EXACT, None, 0)
            handle_setoption(engine, ["setoption", "name", "EvalFile", "value", path])
            self.assertIsNone(engine.tt.probe(cached_key, 1, -5000, 5000, 0)[0])
            self.assertEqual(eval_mod.CURRENT_VALUES_MG["P"], 777)
            self.assertEqual(eval_mod.CURRENT_PST_MG["N"][10], 123)
            engine.tt.store(cached_key, 1, 3141, TT_EXACT, None, 0)
            handle_setoption(engine, ["setoption", "name", "EvalFile", "value", "<empty>"])
            self.assertIsNone(engine.tt.probe(cached_key, 1, -5000, 5000, 0)[0])
            self.assertEqual(eval_mod.CURRENT_VALUES_MG, PIECE_VALUES_MG)
            self.assertEqual(eval_mod.CURRENT_VALUES_EG, PIECE_VALUES_EG)
            self.assertEqual(eval_mod.CURRENT_PST_MG, PST_MG)
            self.assertEqual(eval_mod.CURRENT_PST_EG, PST_EG)
        finally:
            os.remove(path)


    def test_eval_file_rejects_executable_python_without_running_it(self):
        with tempfile.TemporaryDirectory() as directory:
            marker = os.path.join(directory, "executed.txt")
            path = os.path.join(directory, "malicious_eval.py")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(
                    "PIECE_VALUES_MG = {'P':100,'N':320,'B':330,'R':500,'Q':900,'K':20000}\n"
                    "PIECE_VALUES_EG = {'P':120,'N':310,'B':340,'R':550,'Q':950,'K':20000}\n"
                    "PST_MG = {p: [0]*64 for p in 'PNBRQK'}\n"
                    "PST_EG = {p: [0]*64 for p in 'PNBRQK'}\n"
                    f"open({marker!r}, 'w').write('executed')\n"
                )
            before = (
                eval_mod.CURRENT_VALUES_MG.copy(),
                eval_mod.CURRENT_VALUES_EG.copy(),
                {k: v[:] for k, v in eval_mod.CURRENT_PST_MG.items()},
                {k: v[:] for k, v in eval_mod.CURRENT_PST_EG.items()},
            )
            self.assertFalse(load_eval_file(path))
            self.assertFalse(os.path.exists(marker))
            self.assertEqual(eval_mod.CURRENT_VALUES_MG, before[0])
            self.assertEqual(eval_mod.CURRENT_VALUES_EG, before[1])
            self.assertEqual(eval_mod.CURRENT_PST_MG, before[2])
            self.assertEqual(eval_mod.CURRENT_PST_EG, before[3])

    def test_eval_file_rejects_oversized_sources_before_parsing(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "oversized_eval.py")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("#" + ("x" * eval_mod.MAX_EVAL_FILE_BYTES))
            self.assertFalse(load_eval_file(path))

    def test_eval_file_rejects_nested_comprehension_expansion(self):
        source = (
            "PIECE_VALUES_MG = {'P':100,'N':320,'B':330,'R':500,'Q':900,'K':20000}\n"
            "PIECE_VALUES_EG = {'P':120,'N':310,'B':340,'R':550,'Q':950,'K':20000}\n"
            "PST_MG = {p: [{q: [0]*64 for q in 'PNBRQK'}] * 64 for p in 'PNBRQK'}\n"
            "PST_EG = {p: [0]*64 for p in 'PNBRQK'}\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "nested_eval.py")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(source)
            self.assertFalse(load_eval_file(path))