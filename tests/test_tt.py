from array import array
import unittest
from unittest.mock import patch
from pychess_engine.tt import ENTRY_BYTES, MAX_HASH_MB, TT_EXACT, TranspositionTable


class TestTranspositionTable(unittest.TestCase):
    def test_entry_bytes_matches_platform_arrays(self):
        expected = array("Q").itemsize + array("i").itemsize * 2 + array("h").itemsize + array("b").itemsize
        self.assertEqual(ENTRY_BYTES, expected)

    def test_resize_small_and_large_clears_entries(self):
        tt = TranspositionTable(1)
        old_n = tt.size
        self.assertEqual((len(tt.hash), len(tt.move), len(tt.score), len(tt.depth), len(tt.flag)), (old_n,) * 5)
        tt.store(0xDEADBEEF, 3, 123, TT_EXACT, (12, 28, None), 0)
        self.assertEqual(tt.probe(0xDEADBEEF, 3, -1000, 1000, 0), (123, (12, 28, None)))
        actual_mb, new_n = tt.resize(4)
        self.assertGreater(new_n, old_n)
        self.assertLessEqual(actual_mb, 4.0)
        self.assertEqual(len(tt.hash), new_n)
        self.assertEqual(tt.probe(0xDEADBEEF, 1, -1000, 1000, 0), (None, None))

    def test_resize_memory_error_keeps_tt_consistent(self):
        tt = TranspositionTable(1)
        orig_alloc, calls = TranspositionTable._alloc_arrays, {"n": 0}

        def fail_once(n):
            calls["n"] += 1
            if calls["n"] == 1:
                raise MemoryError("simulated OOM")
            return orig_alloc(n)

        with patch.object(TranspositionTable, "_alloc_arrays", side_effect=fail_once):
            with self.assertRaises(MemoryError):
                tt.resize(MAX_HASH_MB)
        self.assertEqual(tt.size, 1024)
        self.assertEqual((len(tt.hash), len(tt.move), len(tt.score), len(tt.depth), len(tt.flag)), (1024,) * 5)
        tt.store(0xCAFE, 1, 42, TT_EXACT, (12, 28, None), 0)
        self.assertEqual(tt.probe(0xCAFE, 1, -100, 100, 0)[0], 42)
