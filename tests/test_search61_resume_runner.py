from __future__ import annotations

import unittest

from tests.test_engine_ab_resume import add_pair, ensure_fixture_batch, game, identity
from tools.benchmark_engine_ab_resume import new_state, record_pair_game, sha256_bytes, ResumeError
from tools.search61_resume_runner import _single_partial_pair, plan_next_batch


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


if __name__ == "__main__":
    unittest.main()
