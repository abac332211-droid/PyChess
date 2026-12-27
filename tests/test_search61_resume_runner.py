from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

from tests.test_engine_ab_resume import add_pair, ensure_fixture_batch, game, identity
from tools.benchmark_engine_ab_resume import new_state, record_pair_game, sha256_bytes, ResumeError
from tools.search61_resume_runner import _engine_config, _single_partial_pair, plan_next_batch
from tools.search61_multibatch_orchestrator import _canonical_opening_fen
from tools.search61_multibatch_recovery import _assert_fastchess_config


class NextBatchPlanningTests(unittest.TestCase):
    def test_fastchess_game_colors_map_to_candidate_ledger_slots(self):
        from tools.search61_resume_runner import _candidate_color_slot
        white_game = {
            "white": "PyChess-candidate",
            "black": "PyChess-baseline",
        }
        black_game = {
            "white": "PyChess-baseline",
            "black": "PyChess-candidate",
        }
        self.assertEqual(_candidate_color_slot(white_game, {"result": "1-0"}), ("candidate_white", "W"))
        self.assertEqual(_candidate_color_slot(white_game, {"result": "0-1"}), ("candidate_white", "L"))
        self.assertEqual(_candidate_color_slot(black_game, {"result": "1-0"}), ("candidate_black", "L"))
        self.assertEqual(_candidate_color_slot(black_game, {"result": "0-1"}), ("candidate_black", "W"))
    def test_partial_pair_id_is_derived_from_durable_state(self):
        state=new_state(identity())
        for pair_id, outcomes in enumerate([("W","D"),("L","W")], start=1):
            add_pair(state,pair_id,outcomes)
        # A fixture of two committed pairs must not yield a repair pair.
        with self.assertRaises(ResumeError):
            _single_partial_pair(state)

        # Use a fresh state with a single actual incomplete pair at its canonical key.
        partial=new_state(identity())
        from tests.test_engine_ab_resume import ensure_fixture_batch, game
        from tools.benchmark_engine_ab_resume import record_pair_game
        ensure_fixture_batch(partial)
        opening=partial["identity"]["opening_order"][0]
        record_pair_game(partial,1,opening,"candidate_white",game(partial,1,"W","first"))
        pair_id,pair=_single_partial_pair(partial)
        self.assertEqual(pair_id,1)
        self.assertEqual(pair["pair_id"],1)
        self.assertEqual(set(pair["games"]),{"candidate_white"})

    def test_empty_trial_starts_at_pair_one_and_keeps_cumulative_round_number(self):
        plan = plan_next_batch(new_state(identity()), batch_pairs=8)
        self.assertEqual(plan, {
            "start_pair": 1,
            "end_pair": 8,
            "fastchess_rounds": 8,
            "new_pairs": 8,
            "expected_new_games": 16,
        })

    def test_next_batch_is_derived_from_complete_pair_ledger(self):
        state = new_state(identity())
        for pair_id, outcomes in enumerate(
            [("W", "D"), ("L", "D"), ("D", "W")], start=1
        ):
            add_pair(state, pair_id, outcomes)
        plan = plan_next_batch(state, batch_pairs=5)
        self.assertEqual(plan["start_pair"], 4)
        self.assertEqual(plan["end_pair"], 8)
        self.assertEqual(plan["fastchess_rounds"], 8)
        self.assertEqual(plan["expected_new_games"], 10)

    def test_next_batch_refuses_to_skip_an_unresolved_partial_pair(self):
        state = new_state(identity())
        ensure_fixture_batch(state)
        opening = state["identity"]["opening_order"][0]
        record_pair_game(
            state, 1, opening, "candidate_white", game(state, 1, "W", "partial")
        )
        with self.assertRaises(ResumeError):
            plan_next_batch(state, batch_pairs=10)

    def test_next_batch_stops_after_an_sprt_boundary(self):
        state = new_state(identity())
        for pair_id in range(1, 514):
            add_pair(state, pair_id, ("W", "W"))
        self.assertEqual(plan_next_batch(state, batch_pairs=10), None)


class OperationalIdentitySourceTests(unittest.TestCase):
    def test_batch_parser_requires_a_trusted_source_epd_suite(self):
        import inspect
        from tools.search61_resume_runner import parse_fastchess_batch
        parameter = inspect.signature(parse_fastchess_batch).parameters["opening_epd_lines"]
        self.assertIs(parameter.default, inspect.Parameter.empty)
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(TypeError):
                parse_fastchess_batch(Path(temporary), {})


class Search61ResourceModeTests(unittest.TestCase):
    def test_fixed_nodes_omits_time_control(self):
        config = _engine_config("candidate", Path("/tmp/candidate"), "fixed_nodes")
        self.assertEqual(config["limit"], {"nodes": 100000, "plies": 0})
        self.assertNotIn("tc", config["limit"])

    def test_fixed_time_uses_clock_without_node_limit(self):
        config = _engine_config("candidate", Path("/tmp/candidate"), "fixed_time")
        self.assertEqual(config["limit"]["nodes"], 0)
        self.assertEqual(config["limit"]["tc"]["time"], 10000)
        self.assertEqual(config["limit"]["tc"]["increment"], 1000)

    def test_telemetry_capture_flags_are_enabled_without_starting_fastchess(self):
        from tools.search61_resume_runner import _base_config
        from tools.benchmark_engine_ab_resume import new_state
        from tests.test_engine_ab_resume import identity
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = _base_config(
                state=new_state(identity()),
                baseline_dir=root / "baseline",
                candidate_dir=root / "candidate",
                opening_file=root / "openings.epd",
                output_dir=root / "output",
                mode="fixed_nodes",
                rounds=1,
                games=2,
            )
        self.assertTrue(config["pgn"]["track_hashfull"])
        self.assertTrue(config["pgn"]["track_latency"])
        self.assertTrue(config["show_latency"])
        self.assertTrue(config["log"]["engine_coms"])

    def test_fixed_nodes_recovery_accepts_nodes_only_and_rejects_mixed_limit(self):
        experiment = identity()
        engine_names = ("PyChess-candidate", "PyChess-baseline")
        config = {
            "rounds": 1,
            "games": 2,
            "seed": experiment["opening_seed"],
            "opening": {"start": 1, "order": 0, "format": 0, "file": "openings.epd"},
            "sprt": {
                "alpha": 0.05, "beta": 0.05, "elo0": 0.0,
                "elo1": 2.0, "enabled": True, "model": "logistic",
            },
            "engines": [
                {
                    "name": name,
                    "limit": {"nodes": 100000, "plies": 0},
                    "options": [["Hash", "32"], ["OwnBook", "false"], ["Threads", "1"]],
                }
                for name in engine_names
            ],
            "concurrency": 1,
            "report_penta": True,
        }
        _assert_fastchess_config(config, experiment, 1)
        mixed = copy.deepcopy(config)
        for engine in mixed["engines"]:
            engine["limit"]["tc"] = {"time": 10000, "increment": 1000}
        with self.assertRaises(ResumeError):
            _assert_fastchess_config(mixed, experiment, 1)


class OpeningEnPassantNormalizationTests(unittest.TestCase):
    def test_pinned_en_passant_is_not_treated_as_legal(self):
        fen = "k3r3/8/8/3pP3/8/8/8/4K3 w - d6"
        self.assertEqual(
            _canonical_opening_fen(fen),
            "k3r3/8/8/3pP3/8/8/8/4K3 w - -",
        )

    def test_legal_en_passant_target_is_preserved(self):
        fen = "k7/8/8/3pP3/8/8/8/4K3 w - d6"
        self.assertEqual(_canonical_opening_fen(fen), fen)

    def test_en_passant_without_adjacent_capturer_is_removed(self):
        fen = "k7/8/8/3p4/8/8/8/4K3 w - d6"
        self.assertEqual(
            _canonical_opening_fen(fen),
            "k7/8/8/3p4/8/8/8/4K3 w - -",
        )


if __name__ == "__main__":
    unittest.main()
