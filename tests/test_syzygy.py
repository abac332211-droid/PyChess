import unittest

from pychess_engine.constants import MATE, MATE_THRESHOLD
from pychess_engine.position import Position, move_to_uci, uci_to_move
from pychess_engine.syzygy import SYZYGY_AVAILABLE, SyzygyManager


class _FakeReader:
    def __init__(self, wdl_fn, dtz_fn=None):
        self._wdl = wdl_fn
        self._dtz = dtz_fn or (lambda b: 4)

    def probe_wdl(self, b):
        return self._wdl(b)

    def probe_dtz(self, b):
        return self._dtz(b)

    def close(self):
        pass


@unittest.skipUnless(SYZYGY_AVAILABLE, "python-chess not installed")
class TestSyzygy(unittest.TestCase):
    def test_cursed_and_blessed_return_zero(self):
        mgr = SyzygyManager()
        pos = Position("4k3/8/8/8/8/8/4P3/4K3 w - - 0 1")
        mgr.reader = _FakeReader(lambda b: 1)
        self.assertEqual(mgr.probe_wdl_leaf(pos), 0)
        mgr.reader = _FakeReader(lambda b: -1)
        self.assertEqual(mgr.probe_wdl_leaf(pos), 0)

    def test_root_aborts_on_partial_probe_failure(self):
        mgr = SyzygyManager()
        calls = {"n": 0}

        def flaky_wdl(b):
            calls["n"] += 1
            if calls["n"] == 2:
                raise KeyError("missing table")
            return -2

        mgr.reader = _FakeReader(flaky_wdl)
        pos = Position("4k3/8/8/8/8/8/3R4/4K3 w - - 0 1")
        mv, sc = mgr.probe_root(pos)
        self.assertIsNone(mv)
        self.assertIsNone(sc)

    def test_root_avoids_threefold_repetition_when_winning(self):
        mgr = SyzygyManager()
        mgr.reader = _FakeReader(lambda b: -2, lambda b: -4)
        pos = Position("4k3/8/8/8/8/8/3R4/4K3 w - - 0 1")
        for _ in range(2):
            for u in ("d2d3", "e8f8", "d3d2", "f8e8"):
                mv = uci_to_move(pos, u)
                self.assertIsNotNone(mv)
                pos.make_move(mv)
        mv, sc = mgr.probe_root(pos)
        self.assertIsNotNone(mv)
        self.assertNotEqual(move_to_uci(mv), "d2d3")
        self.assertGreater(sc, MATE_THRESHOLD - 100)

    def test_root_prioritizes_checkmate_over_50_move_rule(self):
        mgr = SyzygyManager()
        mgr.reader = _FakeReader(lambda b: 0, lambda b: 0)
        # d1d8 توقع كش مات عند halfmove == 100 -> يجب أن تفوز على التعادل
        pos = Position("6k1/5ppp/8/8/8/8/8/3Q2K1 w - - 99 60")
        mgr.max_pieces = 8
        mv, sc = mgr.probe_root(pos)
        self.assertEqual(move_to_uci(mv), "d1d8")
        self.assertEqual(sc, MATE - 1)
