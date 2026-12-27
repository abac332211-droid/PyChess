from __future__ import annotations

import unittest

from tools.search61_position_identity import (
    canonical_epd_identity,
    canonical_fen_state,
    source_epd_identity,
)


class PositionIdentityTests(unittest.TestCase):
    def test_legal_en_passant_is_preserved(self):
        fen = "k7/8/8/3pP3/8/8/8/4K3 w - d6 0 1"
        self.assertEqual(canonical_epd_identity(fen), "k7/8/8/3pP3/8/8/8/4K3 w - d6")

    def test_pinned_en_passant_is_removed(self):
        fen = "k3r3/8/8/3pP3/8/8/8/4K3 w - d6 0 1"
        self.assertEqual(canonical_epd_identity(fen), "k3r3/8/8/3pP3/8/8/8/4K3 w - -")

    def test_en_passant_without_capturer_is_removed(self):
        fen = "k7/8/8/3p4/8/8/8/4K3 w - d6 0 1"
        self.assertEqual(canonical_epd_identity(fen), "k7/8/8/3p4/8/8/8/4K3 w - -")

    def test_source_epd_hash_identity_retains_original_ep_square(self):
        fen = "k3r3/8/8/3pP3/8/8/8/4K3 w - d6 0 1"
        self.assertEqual(
            source_epd_identity(fen),
            "k3r3/8/8/3pP3/8/8/8/4K3 w - d6",
        )
        self.assertNotEqual(source_epd_identity(fen), canonical_epd_identity(fen))

    def test_full_fen_state_keeps_halfmove_and_fullmove_counters(self):
        a = "8/8/8/8/8/8/4k3/6K1 w - - 0 1"
        b = "8/8/8/8/8/8/4k3/6K1 w - - 99 74"
        self.assertEqual(canonical_epd_identity(a), canonical_epd_identity(b))
        self.assertNotEqual(canonical_fen_state(a), canonical_fen_state(b))
        self.assertEqual(len(canonical_fen_state(a).split()), 6)

    def test_full_fen_comparison_rejects_epd_without_counters(self):
        epd = "8/8/8/8/8/8/4k3/6K1 w - -"
        with self.assertRaises(ValueError):
            canonical_fen_state(epd)

    def test_position_comparison_rejects_invalid_board(self):
        with self.assertRaises(ValueError):
            canonical_epd_identity("8/8/8/8/8/8/8/8 w - -")

    def test_benchmark_and_multibatch_adapters_share_legal_ep_identity(self):
        from tools.benchmark_engine_ab import _canonical_fastchess_fen
        from tools.search61_multibatch_orchestrator import _canonical_opening_fen
        from tools.search61_resume_runner import canonical_epd_identity as resume_identity

        cases = (
            "k7/8/8/3pP3/8/8/8/4K3 w - d6 0 1",
            "k3r3/8/8/3pP3/8/8/8/4K3 w - d6 0 1",
            "k7/8/8/3p4/8/8/8/4K3 w - d6 0 1",
        )
        for fen in cases:
            with self.subTest(fen=fen):
                expected = canonical_epd_identity(fen)
                self.assertEqual(_canonical_fastchess_fen(fen), expected)
                self.assertEqual(_canonical_opening_fen(fen), expected)
                self.assertEqual(resume_identity(fen), expected)



if __name__ == "__main__":
    unittest.main()
