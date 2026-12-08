from array import array
import unittest

from pychess_engine.tt import ENTRY_BYTES, TT_EXACT, TranspositionTable


class TestTranspositionTable(unittest.TestCase):
    def test_entry_bytes_matches_platform_arrays(self):
        expected = (
            array("Q").itemsize
            + array("i").itemsize * 2
            + array("h").itemsize
            + array("b").itemsize
        )
        self.assertEqual(ENTRY_BYTES, expected)

    def test_resize_small_and_large_clears_entries(self):
        tt = TranspositionTable(1)
        self.assertEqual(len(tt.hash), tt.size)
        self.assertEqual(len(tt.move), tt.size)
        self.assertEqual(len(tt.score), tt.size)
        self.assertEqual(len(tt.depth), tt.size)
        self.assertEqual(len(tt.flag), tt.size)
        self.assertLessEqual(tt.size * ENTRY_BYTES, 1 * 1024 * 1024)

        tt.store(0xDEADBEEF, 3, 123, TT_EXACT, (12, 28, None), 0)
        score, mv = tt.probe(0xDEADBEEF, 3, -1000, 1000, 0)
        self.assertEqual(score, 123)
        self.assertEqual(mv, (12, 28, None))

        actual_mb, new_n = tt.resize(4)
        self.assertGreaterEqual(new_n, tt.size)
        self.assertLessEqual(actual_mb, 4.0)
        self.assertEqual(len(tt.hash), new_n)
        score_after, mv_after = tt.probe(0xDEADBEEF, 1, -1000, 1000, 0)
        self.assertIsNone(score_after)
        self.assertIsNone(mv_after)
