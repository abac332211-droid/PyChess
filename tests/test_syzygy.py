import unittest
from pychess_engine.constants import MATE, MATE_THRESHOLD
from pychess_engine.position import Position, move_to_uci, uci_to_move
from pychess_engine.syzygy import SYZYGY_AVAILABLE, SyzygyManager


class _FakeReader:
    def __init__(self, wdl_fn, dtz_fn=None):
        self._wdl = wdl_fn
        self._dtz = dtz_fn or (lambda b: -4)

    def probe_wdl(self, b):
        return self._wdl(b)

    def probe_dtz(self, b):
        return self._dtz(b)

    def close(self):
        pass


@unittest.skipUnless(SYZYGY_AVAILABLE, "python-chess not installed")
class TestSyzygy(unittest.TestCase):
    def test_all_wdl_classes_leaf(self):
        mgr = SyzygyManager()
        pos = Position("4k3/8/8/8/8/8/4P3/4K3 w - - 0 1")
        mgr.reader = _FakeReader(lambda b: 2, lambda b: 6)
        self.assertEqual(mgr.probe_wdl_leaf(pos), MATE_THRESHOLD - 6)
        mgr.reader = _FakeReader(lambda b: -2, lambda b: -6)
        self.assertEqual(mgr.probe_wdl_leaf(pos), -(MATE_THRESHOLD - 6))
        for wdl in (1, 0, -1):
            mgr.reader = _FakeReader(lambda b, w=wdl: w, lambda b: 0)
            self.assertEqual(mgr.probe_wdl_leaf(pos), 0)

    def test_root_aborts_on_dtz_failure_or_sign_mismatch(self):
        mgr = SyzygyManager()
        calls = {"n": 0}

        def dtz_fails(b):
            calls["n"] += 1
            if calls["n"] == 2:
                raise KeyError("missing rtbz")
            return -4

        mgr.reader = _FakeReader(lambda b: -2, dtz_fails)
        self.assertEqual(mgr.probe_root(Position("4k3/8/8/8/8/8/3R4/4K3 w - - 0 1")), (None, None))
        mgr.reader = _FakeReader(lambda b: -2, lambda b: 4)
        self.assertEqual(mgr.probe_root(Position("4k3/8/8/8/8/8/3R4/4K3 w - - 0 1")), (None, None))

    def test_root_halfmove_boundaries_near_100(self):
        mgr = SyzygyManager()
        mgr.reader = _FakeReader(lambda b: -2, lambda b: -4)
        self.assertEqual(mgr.probe_root(Position("4k3/8/8/8/8/8/3R4/4K3 w - - 95 50"))[0], None)
        for hm in (97, 98, 99, 100):
            mv, sc = mgr.probe_root(Position(f"4k3/8/8/8/8/8/3R4/4K3 w - - {hm} 50"))
            self.assertIsNotNone(mv)
            self.assertEqual(sc, 0)
        mv_w, sc_w = mgr.probe_root(Position("4k3/8/8/8/8/8/3R4/4K3 w - - 90 50"))
        self.assertEqual(sc_w, MATE_THRESHOLD - 4)

    def test_root_avoids_threefold_and_prioritizes_checkmate(self):
        mgr = SyzygyManager()
        mgr.reader = _FakeReader(lambda b: -2, lambda b: -4)
        pos = Position("4k3/8/8/8/8/8/3R4/4K3 w - - 0 1")
        for _ in range(2):
            for u in ("d2d3", "e8f8", "d3d2", "f8e8"):
                pos.make_move(uci_to_move(pos, u))
        mv, sc = mgr.probe_root(pos)
        self.assertNotEqual(move_to_uci(mv), "d2d3")
        self.assertGreater(sc, MATE_THRESHOLD - 100)

        mgr.reader = _FakeReader(lambda b: 0, lambda b: 0)
        mgr.max_pieces = 8
        mv_m, sc_m = mgr.probe_root(Position("6k1/5ppp/8/8/8/8/8/3Q2K1 w - - 99 60"))
        self.assertEqual((move_to_uci(mv_m), sc_m), ("d1d8", MATE - 1))
