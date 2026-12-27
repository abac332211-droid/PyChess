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




    def test_fixed_time_parser_adapter_validates_canonical_position(self):
        import json
        import hashlib
        import tempfile
        from pathlib import Path
        from tools.search61_fixed_time_runner import _parse_fixed_time_batch
        from tools.search61_resume_runner import OPENING_SEED, fastchess_opening_order
        from tools.search61_position_identity import canonical_epd_identity
        from tools import benchmark_engine_ab as bench

        source_fen = "8/8/8/8/8/8/4k3/6K1 w - - 0 1"
        source_epd = " ".join(source_fen.split()[:4])
        order = [source_epd] + ["8/8/8/8/8/8/4k3/6K1 w - -"] * 639
        order = list(dict.fromkeys(order)) if False else order
        identity = {
            "opening_order": [hashlib.sha256(line.encode("utf-8")).hexdigest() for line in [source_epd] * 640],
        }
        # The parser accepts the single trusted repair opening for the requested pair.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            batch = root / "batch"
            batch.mkdir()
            opening = root / "repair.epd"
            opening.write_text(source_epd + "\\n", encoding="utf-8")
            start = canonical_epd_identity(source_fen)
            events = [
                {"event": "game_started", "game": 1, "round": 1, "white": "PyChess-candidate", "black": "PyChess-baseline", "start_fen": source_fen},
                {"event": "game_finished", "game": 1, "round": 1, "result": "1/2-1/2", "plies": 0, "pgn_game_id": 1, "termination": "normal", "reason": "Draw by insufficient mating material"},
            ]
            (batch / "events.ndjson").write_text("".join(json.dumps(item) + "\\n" for item in events), encoding="utf-8")
            (batch / "games.pgn").write_text(
                '[Event "fixed-time adapter fixture"]\\n[Site "unit-test"]\\n[Round "1"]\\n[GameId "1"]\\n'
                '[White "PyChess-candidate"]\\n[Black "PyChess-baseline"]\\n[Result "1/2-1/2"]\\n'
                f'[Termination "normal"]\\n[FEN "{source_fen}"]\\n\\n1/2-1/2\\n',
                encoding="utf-8",
            )
            state = {"identity": identity}
            parsed = _parse_fixed_time_batch(
                batch, state, opening, pair_override=1, expected_candidate_color="candidate_white"
            )
            self.assertEqual(parsed["started_games"], 1)
            self.assertEqual(parsed["legs"][0]["pair_id"], 1)
            self.assertEqual(parsed["legs"][0]["opening_sha256"], identity["opening_order"][0])

    def test_recovery_adapter_accepts_legal_ep_equivalence_and_rejects_illegal_difference(self):
        from tools.search61_multibatch_recovery import _recovery_opening_matches
        legal = "k7/8/8/3pP3/8/8/8/4K3 w - d6 0 1"
        self.assertTrue(_recovery_opening_matches(legal, legal))
        pinned_source = "k3r3/8/8/3pP3/8/8/8/4K3 w - d6"
        normalized = "k3r3/8/8/3pP3/8/8/8/4K3 w - -"
        self.assertTrue(_recovery_opening_matches(normalized, pinned_source))
        different = "k3r3/8/8/3p4/8/8/8/4K3 w - -"
        self.assertFalse(_recovery_opening_matches(normalized, different))

    def test_crash_probe_adapter_validates_opening_through_shared_identity(self):
        from tools.search61_crash_window_probe import _validate_crash_probe_opening
        legal = "k7/8/8/3pP3/8/8/8/4K3 w - d6 0 1"
        _validate_crash_probe_opening(legal, legal)
        with self.assertRaisesRegex(ValueError, "differs"):
            _validate_crash_probe_opening(
                "k3r3/8/8/3pP3/8/8/8/4K3 w - - 0 1",
                "k7/8/8/3pP3/8/8/8/4K3 w - d6",
            )


if __name__ == "__main__":
    unittest.main()
