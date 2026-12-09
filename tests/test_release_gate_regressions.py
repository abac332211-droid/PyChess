"""Regression coverage for release-gate fixes in EvalFile, UCI and Syzygy."""
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pychess_engine import eval as eval_mod
from pychess_engine.uci import handle_setoption


class EvalFileBoundsTests(unittest.TestCase):
    def test_extreme_finite_coefficients_are_rejected_atomically(self):
        before = (
            dict(eval_mod.CURRENT_VALUES_MG),
            dict(eval_mod.CURRENT_VALUES_EG),
            {k: v[:] for k, v in eval_mod.CURRENT_PST_MG.items()},
            {k: v[:] for k, v in eval_mod.CURRENT_PST_EG.items()},
        )
        source = """
PIECE_VALUES_MG = {"P": 1e308, "N": 1e308, "B": 1e308, "R": 1e308, "Q": 1e308, "K": 1e308}
PIECE_VALUES_EG = {"P": 1, "N": 1, "B": 1, "R": 1, "Q": 1, "K": 1}
PST_MG = {p: [0] * 64 for p in "PNBRQK"}
PST_EG = {p: [0] * 64 for p in "PNBRQK"}
"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "extreme_eval.py"
            path.write_text(source, encoding="utf-8")
            self.assertFalse(eval_mod.load_eval_file(str(path)))
        self.assertEqual(before[0], eval_mod.CURRENT_VALUES_MG)
        self.assertEqual(before[1], eval_mod.CURRENT_VALUES_EG)
        self.assertEqual(before[2], eval_mod.CURRENT_PST_MG)
        self.assertEqual(before[3], eval_mod.CURRENT_PST_EG)


class EvalResetTests(unittest.TestCase):
    def test_empty_evalfile_restores_all_default_tables(self):
        cleared = []
        engine = SimpleNamespace(
            lock=threading.Lock(),
            active_searcher=None,
            tt=SimpleNamespace(clear=lambda: cleared.append(True)),
        )
        eval_mod.CURRENT_VALUES_MG["P"] = 12345
        eval_mod.CURRENT_PST_EG["K"][0] = 12345
        handle_setoption(engine, ["setoption", "name", "EvalFile", "value", "<empty>"])
        self.assertEqual(eval_mod.CURRENT_VALUES_MG, eval_mod.PIECE_VALUES_MG)
        self.assertEqual(eval_mod.CURRENT_VALUES_EG, eval_mod.PIECE_VALUES_EG)
        self.assertEqual(eval_mod.CURRENT_PST_MG, eval_mod.PST_MG)
        self.assertEqual(eval_mod.CURRENT_PST_EG, eval_mod.PST_EG)
        self.assertEqual(cleared, [True])


if __name__ == "__main__":
    unittest.main()
