from array import array
import unittest
from unittest.mock import patch
from pychess_engine.tt import ENTRY_BYTES, MAX_HASH_MB, TT_EXACT, TranspositionTable


class TestTranspositionTable(unittest.TestCase):
    def test_entry_bytes_matches_platform_arrays(self):
        expected = array("Q").itemsize + array("i").itemsize * 2 + array("h").itemsize + array("b").itemsize
        self.assertEqual(ENTRY_BYTES, expected)

    def test_alloc_arrays_zero_initializes_every_slot(self):
        arrays = TranspositionTable._alloc_arrays(12)
        hash_array, move_array, score_array, depth_array, flag_array = arrays
        self.assertEqual(
            tuple(len(a) for a in arrays),
            (12, 12, 12, 12, 12),
        )
        self.assertEqual(list(hash_array), [0] * 12)
        self.assertEqual(list(move_array), [-1] * 12)
        self.assertEqual(list(score_array), [0] * 12)
        self.assertEqual(list(depth_array), [0] * 12)
        self.assertEqual(list(flag_array), [0] * 12)

    def test_clear_invalidates_entries_without_changing_array_lengths(self):
        tt = TranspositionTable(1)
        size = tt.size
        tt.store(0xABCD, 3, 123, TT_EXACT, (12, 28, None), 0)
        tt.clear()
        self.assertEqual(tt.probe(0xABCD, 1, -1000, 1000, 0), (None, None))
        self.assertEqual(
            (len(tt.hash), len(tt.move), len(tt.score), len(tt.depth), len(tt.flag)),
            (size,) * 5,
        )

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
            actual_mb, new_n = tt.resize(MAX_HASH_MB)
        self.assertEqual(new_n, 1024)
        self.assertAlmostEqual(actual_mb, (1024 * ENTRY_BYTES) / (1024.0 * 1024.0))
        self.assertEqual(tt.size, 1024)
        self.assertEqual((len(tt.hash), len(tt.move), len(tt.score), len(tt.depth), len(tt.flag)), (1024,) * 5)
        tt.store(0xCAFE, 1, 42, TT_EXACT, (12, 28, None), 0)
        self.assertEqual(tt.probe(0xCAFE, 1, -100, 100, 0)[0], 42)

    def test_resize_preserves_live_table_when_target_and_fallback_both_fail(self):
        tt = TranspositionTable(1)
        tt.store(0xBEEF, 4, 321, TT_EXACT, (12, 28, None), 0)
        old_arrays = (tt.hash, tt.move, tt.score, tt.depth, tt.flag)
        old_size, old_mask = tt.size, tt.mask

        def always_fail(_size):
            raise MemoryError("simulated total allocation failure")

        with patch.object(TranspositionTable, "_alloc_arrays", side_effect=always_fail):
            with self.assertRaisesRegex(MemoryError, "previous table"):
                tt.resize(MAX_HASH_MB)

        self.assertEqual((tt.size, tt.mask), (old_size, old_mask))
        self.assertEqual(
            (len(tt.hash), len(tt.move), len(tt.score), len(tt.depth), len(tt.flag)),
            (old_size,) * 5,
        )
        self.assertTrue(all(current is previous for current, previous in zip(
            (tt.hash, tt.move, tt.score, tt.depth, tt.flag), old_arrays
        )))
        self.assertEqual(tt.probe(0xBEEF, 4, -1000, 1000, 0), (321, (12, 28, None)))

    def test_resize_rejects_non_integer_megabyte_values(self):
        tt = TranspositionTable(1)
        for invalid in (True, False, 1.5, "2", None):
            with self.subTest(invalid=invalid):
                with self.assertRaises(TypeError):
                    tt.resize(invalid)

    def test_clear_zeroes_every_entry_preserving_arrays_and_table_identity(self):
        tt = TranspositionTable(4)
        size, mask = tt.size, tt.mask
        arrays = (tt.hash, tt.move, tt.score, tt.depth, tt.flag)
        for target, value in zip(arrays, (0xABCDEF, 123, -456, 19, 2)):
            target[:] = array(target.typecode, [value]) * len(target)

        tt.clear()

        self.assertEqual((tt.size, tt.mask), (size, mask))
        self.assertTrue(all(current is previous for current, previous in zip(
            (tt.hash, tt.move, tt.score, tt.depth, tt.flag), arrays
        )))
        self.assertTrue(all(value == 0 for value in tt.hash))
        self.assertTrue(all(value == -1 for value in tt.move))
        self.assertTrue(all(value == 0 for value in tt.score))
        self.assertTrue(all(value == 0 for value in tt.depth))
        self.assertTrue(all(value == 0 for value in tt.flag))
        self.assertEqual((len(tt.hash), len(tt.move), len(tt.score), len(tt.depth), len(tt.flag)), (size,) * 5)

        tt.store(0xABC123, 5, 231, TT_EXACT, (11, 27, "Q"), 0)
        self.assertEqual(tt.probe(0xABC123, 5, -1000, 1000, 0), (231, (11, 27, "Q")))

    def test_clear_scratch_buffer_is_bounded_by_fixed_chunk_not_table_size(self):
        tt = TranspositionTable(8)
        self.assertGreater(tt.size, tt.CLEAR_CHUNK_ENTRIES * 2)
        observed = []
        original = tt._clear_array_chunked

        def record_scratch(target, value):
            scratch_entries = original(target, value)
            observed.append(scratch_entries)
            return scratch_entries

        with patch.object(tt, "_clear_array_chunked", side_effect=record_scratch):
            tt.clear()

        self.assertEqual(len(observed), 5)
        self.assertTrue(all(0 < n <= tt.CLEAR_CHUNK_ENTRIES for n in observed))
        self.assertTrue(all(n < tt.size for n in observed))

