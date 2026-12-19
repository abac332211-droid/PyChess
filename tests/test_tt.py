from array import array
import unittest
from unittest.mock import patch
from pychess_engine.constants import MATE, MATE_THRESHOLD
from pychess_engine.tt import (ENTRY_BYTES, MAX_HASH_MB, TT_EXACT, TT_LOWER, TT_UPPER, TranspositionTable, decode_move, encode_move)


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


    def test_store_without_move_preserves_existing_move_for_same_hash(self):
        tt = TranspositionTable(1)
        key = 0xA51CE
        previous_move = (12, 28, None)
        tt.store(key, 6, 75, TT_EXACT, previous_move, 0)

        # A score-only update for the same position must not erase the
        # previously discovered legal move used for ordering/PV continuation.
        tt.store(key, 6, 0, TT_EXACT, None, 0)

        self.assertEqual(tt.get_move(key), previous_move)
        self.assertEqual(
            tt.probe(key, 6, -100, 100, 0),
            (0, previous_move),
        )

    def test_store_without_move_does_not_retain_move_from_colliding_hash(self):
        tt = TranspositionTable(1)
        first_key = 0x1234
        second_key = first_key + tt.size
        first_move = (12, 28, None)
        self.assertEqual(first_key & tt.mask, second_key & tt.mask)

        tt.store(first_key, 8, 100, TT_EXACT, first_move, 0)
        tt.store(second_key, 8, 0, TT_EXACT, None, 0)

        self.assertIsNone(tt.get_move(second_key))
        self.assertEqual(tt.probe(second_key, 8, -100, 100, 0), (0, None))
        self.assertEqual(tt.probe(first_key, 1, -100, 100, 0), (None, None))

    def test_store_with_new_move_replaces_previous_move(self):
        tt = TranspositionTable(1)
        key = 0x5A5A
        first_move = (12, 28, None)
        next_move = (52, 36, None)
        tt.store(key, 4, 20, TT_EXACT, first_move, 0)
        tt.store(key, 4, 30, TT_EXACT, next_move, 0)
        self.assertEqual(tt.get_move(key), next_move)

    def test_probe_respects_exact_lower_and_upper_bounds_and_depth(self):
        tt = TranspositionTable(1)
        exact_key, lower_key, upper_key = 0x1001, 0x2002, 0x3003
        move = (12, 28, None)

        tt.store(exact_key, 5, 120, TT_EXACT, move, 0)
        self.assertEqual(tt.probe(exact_key, 5, 1000, 1100, 0), (120, move))

        tt.store(lower_key, 5, 120, TT_LOWER, move, 0)
        self.assertEqual(tt.probe(lower_key, 5, -100, 120, 0), (120, move))
        self.assertEqual(tt.probe(lower_key, 5, -100, 121, 0), (None, move))

        tt.store(upper_key, 5, -120, TT_UPPER, move, 0)
        self.assertEqual(tt.probe(upper_key, 5, -120, 100, 0), (-120, move))
        self.assertEqual(tt.probe(upper_key, 5, -121, 100, 0), (None, move))
        self.assertEqual(tt.probe(upper_key, 6, -100, 100, 0), (None, move))

    def test_mate_scores_are_normalized_across_probe_ply(self):
        tt = TranspositionTable(1)
        positive_key, negative_key = 0x4004, 0x5005

        tt.store(positive_key, 7, MATE - 12, TT_EXACT, None, 7)
        tt.store(negative_key, 7, -MATE + 12, TT_EXACT, None, 7)

        self.assertEqual(
            tt.probe(positive_key, 7, -MATE, MATE, 2)[0],
            MATE - 7,
        )
        self.assertEqual(
            tt.probe(negative_key, 7, -MATE, MATE, 2)[0],
            -MATE + 7,
        )

    def test_mate_threshold_boundary_is_not_misnormalized(self):
        tt = TranspositionTable(1)
        positive_key, negative_key = 0x6006, 0x7007

        tt.store(positive_key, 3, MATE_THRESHOLD, TT_EXACT, None, 8)
        tt.store(negative_key, 3, -MATE_THRESHOLD, TT_EXACT, None, 8)

        self.assertEqual(
            tt.probe(positive_key, 3, -MATE, MATE, 1)[0],
            MATE_THRESHOLD,
        )
        self.assertEqual(
            tt.probe(negative_key, 3, -MATE, MATE, 1)[0],
            -MATE_THRESHOLD,
        )

    def test_move_encoding_round_trips_all_promotion_symbols(self):
        moves = (
            (0, 63, None),
            (63, 0, "N"),
            (63, 0, "B"),
            (63, 0, "R"),
            (63, 0, "Q"),
            (0, 63, "n"),
            (0, 63, "b"),
            (0, 63, "r"),
            (0, 63, "q"),
        )
        for move in moves:
            with self.subTest(move=move):
                self.assertEqual(decode_move(encode_move(move)), move)


    def test_same_key_shallower_store_keeps_entire_deeper_entry(self):
        tt = TranspositionTable(1)
        key = 0x71001
        move = (12, 28, None)

        tt.store(key, 7, 300, TT_LOWER, move, 0)
        tt.store(key, 4, 0, TT_EXACT, None, 0)

        self.assertEqual(tt.probe(key, 7, -100, 300, 0), (300, move))
        self.assertEqual(tt.probe(key, 8, -100, 300, 0), (None, move))

    def test_same_key_equal_depth_updates_score_and_bound_but_keeps_move(self):
        tt = TranspositionTable(1)
        key = 0x71002
        move = (12, 28, None)

        tt.store(key, 5, 90, TT_EXACT, move, 0)
        tt.store(key, 5, -30, TT_UPPER, None, 0)

        self.assertEqual(tt.probe(key, 5, -30, 100, 0), (-30, move))
        self.assertEqual(tt.probe(key, 5, -31, 100, 0), (None, move))

    def test_same_key_deeper_score_only_update_refreshes_metadata_and_keeps_move(self):
        tt = TranspositionTable(1)
        key = 0x71003
        move = (12, 28, None)

        tt.store(key, 4, 25, TT_EXACT, move, 0)
        tt.store(key, 6, 120, TT_LOWER, None, 0)

        self.assertEqual(tt.probe(key, 6, -100, 120, 0), (120, move))
        self.assertEqual(tt.probe(key, 6, -100, 121, 0), (None, move))
        self.assertEqual(tt.probe(key, 7, -100, 121, 0), (None, move))

    def test_score_only_store_in_empty_slot_creates_no_move(self):
        tt = TranspositionTable(1)
        key = 0x71004

        tt.store(key, 3, 40, TT_EXACT, None, 0)

        self.assertEqual(tt.probe(key, 3, -100, 100, 0), (40, None))
        self.assertIsNone(tt.get_move(key))


    def test_score_only_update_keeps_ordering_hint_but_invalidates_pv_provenance(self):
        tt = TranspositionTable(1)
        key = 0x71005
        old_move = (12, 28, None)

        tt.store(key, 3, 65, TT_EXACT, old_move, 0)
        tt.store(key, 4, 0, TT_EXACT, None, 0)

        # Score metadata belongs to the new depth-4 entry. The retained move
        # came from the old depth-3 entry: keep it for ordering, not as PV proof.
        self.assertEqual(tt.probe(key, 4, -100, 100, 0), (0, old_move))
        self.assertEqual(tt.get_move(key), old_move)
        self.assertIsNone(tt.get_pv_move(key, required_depth=4))

    def test_new_exact_move_is_eligible_for_pv_at_its_stored_depth(self):
        tt = TranspositionTable(1)
        key = 0x71006
        old_move = (12, 28, None)
        current_move = (52, 36, None)

        tt.store(key, 3, 65, TT_EXACT, old_move, 0)
        tt.store(key, 5, 80, TT_EXACT, current_move, 0)

        self.assertEqual(tt.get_move(key), current_move)
        self.assertEqual(tt.get_pv_move(key, required_depth=5), current_move)
        self.assertIsNone(tt.get_pv_move(key, required_depth=6))
