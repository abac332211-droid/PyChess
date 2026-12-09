import os
import tempfile
import unittest
from pychess_engine.eval import VERIFY_FENS, load_eval_file, reset_eval_defaults, verify_tapered_eval
from pychess_engine.position import Position

try:
    import chess
    HAS_CHESS = True
except ImportError:
    HAS_CHESS = False


class TestEval(unittest.TestCase):
    def tearDown(self):
        reset_eval_defaults()

    @unittest.skipUnless(HAS_CHESS, "python-chess not installed")
    def test_tapered_eval_matches_reference_across_18_fens(self):
        for fen in VERIFY_FENS:
            with self.subTest(fen=fen):
                ok, data = verify_tapered_eval(Position, fen)
                self.assertTrue(ok, f"Eval mismatch for {fen}: {data}")

    def test_extreme_finite_eval_values_are_rejected_atomically(self):
        import pychess_engine.eval as eval_mod

        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
            f.write("PIECE_VALUES_MG = {'P':111,'N':320,'B':330,'R':500,'Q':900,'K':20000}\\n")
            f.write("PIECE_VALUES_EG = {'P':888,'N':310,'B':340,'R':550,'Q':950,'K':20000}\\n")
            f.write("PST_MG = {p: [0]*64 for p in 'PNBRQK'}\\nPST_EG = {p: [0]*64 for p in 'PNBRQK'}\\n")
            good_path = f.name
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
            f.write("PIECE_VALUES_MG = {'P':111,'N':320,'B':330,'R':500,'Q':900,'K':20000}\\n")
            f.write("PIECE_VALUES_EG = {'P':1e308,'N':310,'B':340,'R':550,'Q':950,'K':20000}\\n")
            f.write("PST_MG = {p: [0]*64 for p in 'PNBRQK'}\\nPST_EG = {p: [0]*64 for p in 'PNBRQK'}\\n")
            bad_path = f.name
        try:
            self.assertTrue(load_eval_file(good_path))
            before = Position("4k3/8/8/8/8/8/7P/4K3 w - - 0 1").evaluate()
            self.assertEqual(before, 888)
            self.assertFalse(load_eval_file(bad_path))
            self.assertEqual(Position("4k3/8/8/8/8/8/7P/4K3 w - - 0 1").evaluate(), before)
            self.assertLessEqual(max(abs(v) for v in eval_mod.CURRENT_VALUES_EG.values()), eval_mod.MAX_EVAL_COMPONENT)
        finally:
            os.remove(good_path)
            os.remove(bad_path)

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
