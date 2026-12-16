import unittest
from pathlib import Path
from unittest.mock import patch

from pychess_engine.constants import START_FEN
from pychess_engine.position import Position, uci_to_move
from tools.benchmark_opponent_tuning import (
    ALLOWED_PROFILE_FIELDS,
    CONFIRMATION_OPENINGS,
    FINAL_CONFIRMATION_OPENINGS,
    _validate_stage_overrides,
    _opening_final_positions,
    run_experiment,
)
from tools.benchmark_opponent_strength import (
    OPENINGS,
    _game_record,
    _termination_status,
    bootstrap_mean_interval,
    elo_from_score,
    summarize_pairs,
    wilson_interval,
    exact_paired_sign_test,
    validate_openings,
)


class OpponentCalibrationTests(unittest.TestCase):
    def test_all_paired_opening_lines_are_legal_from_start_position(self):
        validate_openings()
        self.assertEqual(len(OPENINGS), 20)
        for name, line in OPENINGS:
            position = Position(START_FEN, strict_fen=True)
            for token in line:
                move = uci_to_move(position, token)
                self.assertIsNotNone(move, (name, token, position.to_fen()))
                position.make_move(move)

    def test_confirmation_openings_are_legal_and_disjoint_from_exploration(self):
        validate_openings(CONFIRMATION_OPENINGS)
        exploration_names = {name for name, _ in OPENINGS}
        confirmation_names = {name for name, _ in CONFIRMATION_OPENINGS}
        self.assertEqual(len(CONFIRMATION_OPENINGS), 20)
        self.assertEqual(len(confirmation_names), 20)
        self.assertFalse(exploration_names & confirmation_names)
        exploration_lines = {line for _, line in OPENINGS}
        confirmation_lines = {line for _, line in CONFIRMATION_OPENINGS}
        self.assertFalse(exploration_lines & confirmation_lines)

    def test_final_confirmation_openings_are_legal_and_disjoint_from_both_prior_sets(self):
        validate_openings(FINAL_CONFIRMATION_OPENINGS)
        self.assertEqual(len(FINAL_CONFIRMATION_OPENINGS), 20)
        all_sets = (OPENINGS, CONFIRMATION_OPENINGS, FINAL_CONFIRMATION_OPENINGS)
        for index, left in enumerate(all_sets):
            left_names = {name for name, _ in left}
            left_lines = {line for _, line in left}
            for right in all_sets[index + 1:]:
                right_names = {name for name, _ in right}
                right_lines = {line for _, line in right}
                self.assertFalse(left_names & right_names)
                self.assertFalse(left_lines & right_lines)
                self.assertFalse(
                    _opening_final_positions(left) & _opening_final_positions(right)
                )

    def test_final_confirmation_stage_runs_all_four_pairs_on_new_holdout(self):
        profile = {
            "depth": 3,
            "multipv": 1,
            "max_loss_cp": 0,
            "mate_slack": 0,
        }
        overrides = {
            1: {"depth": 2, "multipv": 5, "max_loss_cp": 300, "mate_slack": 4},
            2: {"depth": 3, "multipv": 4, "max_loss_cp": 15, "mate_slack": 3},
            3: dict(profile),
            4: {"depth": 4, "multipv": 2, "max_loss_cp": 30, "mate_slack": 1},
            5: {"depth": 5, "multipv": 1, "max_loss_cp": 0, "mate_slack": 0},
        }
        fake_report = {"summary": {"verdict": "INCONCLUSIVE"}}
        with patch(
            "tools.benchmark_opponent_tuning.run_calibration",
            return_value=fake_report,
        ) as run:
            reports = run_experiment(
                "confirm-final",
                "l2-max-loss-15",
                None,
                overrides,
                20,
                20261216,
                Path("unused-final-confirmation.json"),
            )
        self.assertEqual(len(reports), 4)
        self.assertEqual(run.call_count, 4)
        self.assertEqual(
            [call.args[:3] for call in run.call_args_list],
            [(1, 2, 20), (2, 3, 20), (3, 4, 20), (4, 5, 20)],
        )
        self.assertEqual(
            [call.kwargs["checkpoint_path"].name for call in run.call_args_list],
            [
                "unused-final-confirmation-1-2.json",
                "unused-final-confirmation-2-3.json",
                "unused-final-confirmation-3-4.json",
                "unused-final-confirmation-4-5.json",
            ],
        )
        for call in run.call_args_list:
            self.assertIs(call.kwargs["opening_set"], FINAL_CONFIRMATION_OPENINGS)
            self.assertEqual(
                call.kwargs["experiment"]["opening_set_id"],
                "final-independent-confirmation-holdout-v2",
            )
            self.assertEqual(
                call.kwargs["experiment"]["profile_overrides"]["2"]["max_loss_cp"],
                15,
            )

    def test_final_confirmation_rejects_reduced_pair_count(self):
        overrides = {
            level: {
                "depth": 2,
                "multipv": 1,
                "max_loss_cp": 0,
                "mate_slack": 0,
            }
            for level in range(1, 6)
        }
        with self.assertRaises(ValueError):
            run_experiment(
                "confirm-final", "underpowered", None, overrides, 19, 1,
                Path("unused-underpowered.json"),
            )

    def test_level_tuning_stage_guards_freeze_the_correct_reference_profiles(self):
        complete = {key: 1 for key in ALLOWED_PROFILE_FIELDS}
        _validate_stage_overrides("explore-l2", {2: {"max_loss_cp": 120}})
        _validate_stage_overrides("explore-l1", {
            1: {"max_loss_cp": 300},
            2: complete,
        })
        _validate_stage_overrides("explore-l5", {5: {"depth": 4}})
        _validate_stage_overrides("confirm", {
            level: complete for level in range(1, 6)
        })
        _validate_stage_overrides("confirm-final", {
            level: complete for level in range(1, 6)
        })
        with self.assertRaises(ValueError):
            _validate_stage_overrides("explore-l1", {1: {"max_loss_cp": 300}})
        with self.assertRaises(ValueError):
            _validate_stage_overrides("explore-l5", {
                4: {"depth": 4}, 5: {"depth": 5}
            })
        with self.assertRaises(ValueError):
            _validate_stage_overrides("explore-l2", {
                2: {"max_loss_cp": 120}, 3: {"depth": 3}
            })

    def test_bootstrap_interval_is_reproducible_and_ordered(self):
        values = [0.5, 0.75, 1.0, 0.25, 0.75, 0.5]
        first = bootstrap_mean_interval(values, seed=1234, resamples=2000)
        second = bootstrap_mean_interval(values, seed=1234, resamples=2000)
        self.assertEqual(first, second)
        self.assertLessEqual(first[0], first[1])

    def test_pair_level_wilson_and_exact_sign_test_remain_informative_at_ceiling(self):
        interval = wilson_interval(20, 20)
        self.assertLess(interval[0], 1.0)
        self.assertGreater(interval[0], 0.5)
        self.assertEqual(exact_paired_sign_test(20, 0), 2 / (2 ** 20))

        pairs = [
            {"games": [{"score_lower": 0.0}, {"score_lower": 0.0}]}
            for _ in range(20)
        ]
        result = summarize_pairs(pairs, seed=20261216)
        self.assertEqual(result["higher_level_pair_wins"], 20)
        self.assertEqual(result["lower_level_pair_wins"], 0)
        self.assertEqual(result["tied_pairs"], 0)
        self.assertTrue(result["bootstrap_degenerate"])
        self.assertLess(result["higher_level_pair_win_rate_95_wilson"][0], 1.0)
        self.assertEqual(result["paired_sign_test_p_two_sided"], 2 / (2 ** 20))

    def test_pair_level_sign_test_excludes_and_reports_ties(self):
        pairs = (
            [{"games": [{"score_lower": 0.0}, {"score_lower": 0.0}]} for _ in range(10)]
            + [{"games": [{"score_lower": 1.0}, {"score_lower": 1.0}]} for _ in range(3)]
            + [{"games": [{"score_lower": 0.0}, {"score_lower": 1.0}]} for _ in range(7)]
        )
        result = summarize_pairs(pairs, seed=11)
        self.assertEqual(result["higher_level_pair_wins"], 10)
        self.assertEqual(result["lower_level_pair_wins"], 3)
        self.assertEqual(result["tied_pairs"], 7)
        self.assertGreater(result["paired_sign_test_p_two_sided"], 0.05)
        self.assertEqual(result["verdict"], "INCONCLUSIVE")

    def test_score_to_elo_handles_extreme_scores_without_infinity(self):
        self.assertIsNone(elo_from_score(0.0))
        self.assertIsNone(elo_from_score(1.0))
        self.assertAlmostEqual(elo_from_score(0.5), 0.0)
        self.assertGreater(elo_from_score(0.75), 0.0)
        self.assertLess(elo_from_score(0.25), 0.0)

    def test_color_swapped_pair_is_the_statistical_unit(self):
        pairs = [
            {"games": [{"score_lower": 0.0}, {"score_lower": 0.0}]},
            {"games": [{"score_lower": 0.0}, {"score_lower": 0.5}]},
            {"games": [{"score_lower": 0.5}, {"score_lower": 0.0}]},
        ]
        result = summarize_pairs(pairs, seed=7, min_pairs=2)
        self.assertEqual(result["complete_opening_pairs"], 3)
        self.assertEqual(result["incomplete_opening_pairs"], 0)
        self.assertAlmostEqual(result["higher_level_score"], 5.0 / 6.0)
        self.assertIn(result["verdict"], {
            "EVIDENCE_HIGHER_LEVEL_STRONGER",
            "INCONCLUSIVE",
            "INSUFFICIENT_SAMPLE",
        })

    def test_incomplete_color_swap_pair_disables_strength_conclusion(self):
        pairs = [
            {"games": [{"score_lower": 0.0}, {"score_lower": None}]},
            {"games": [{"score_lower": 0.0}, {"score_lower": 0.0}]},
        ]
        result = summarize_pairs(pairs, seed=8, min_pairs=1)
        self.assertEqual(result["verdict"], "INCOMPLETE")
        self.assertIsNone(result["score_95_ci"])
        self.assertEqual(result["incomplete_opening_pairs"], 1)

    def test_checkmate_and_automatic_draw_take_precedence_at_the_ply_cap(self):
        mate_at_cap = Position("6rk/5Npp/8/8/8/8/8/6K1 b - - 150 60")
        self.assertEqual(_termination_status(mate_at_cap, 300, 300), "checkmate")

        draw_at_cap = Position("4k3/8/8/8/8/8/3R4/4K3 w - - 150 80")
        self.assertEqual(
            _termination_status(draw_at_cap, 300, 300), "seventyfive_moves"
        )

    def test_nonterminal_position_at_optional_cap_is_censored_and_auditable(self):
        position = Position(START_FEN, strict_fen=True)
        moves = ("e2e4", "e7e5", "g1f3", "b8c6", "f1b5")
        for token in moves:
            move = uci_to_move(position, token)
            self.assertIsNotNone(move, token)
            position.make_move(move)

        self.assertEqual(
            _termination_status(position, 300, 300), "ply_cap_censored"
        )
        record = _game_record(
            position, list(moves), "test-opening", True,
            "ply_cap_censored", {"lower": 3, "higher": 2},
            {"lower": 1.25, "higher": 1.5},
        )
        self.assertIsNone(record["score_lower"])
        self.assertEqual(record["plies"], len(moves))
        self.assertEqual(record["final_fen"], position.to_fen())
        self.assertEqual(record["final_halfmove_clock"], position.halfmove)
        self.assertEqual(record["final_repetition_count"], position.repetition_count())
        self.assertEqual(record["moves_uci"], list(moves))
        self.assertIsInstance(record["claimable_draws_at_end"], list)

    def test_threefold_and_fifty_move_claims_are_not_automatically_adjudicated(self):
        position = Position()
        cycle = ("g1f3", "g8f6", "f3g1", "f6g8")
        for token in cycle * 2:
            move = uci_to_move(position, token)
            self.assertIsNotNone(move, token)
            position.make_move(move)

        self.assertEqual(position.repetition_count(), 3)
        self.assertTrue(position.has_draw_claim_option())
        self.assertIsNone(_termination_status(position, len(cycle) * 2, None))

        at_99 = Position("4k3/8/8/8/8/8/3R4/4K3 w - - 99 50")
        self.assertTrue(at_99.has_draw_claim_option())
        self.assertIsNone(_termination_status(at_99, 99, None))

    def test_fivefold_repetition_remains_an_automatic_termination(self):
        position = Position()
        cycle = ("g1f3", "g8f6", "f3g1", "f6g8")
        for token in cycle * 4:
            move = uci_to_move(position, token)
            self.assertIsNotNone(move, token)
            position.make_move(move)

        self.assertEqual(position.repetition_count(), 5)
        self.assertEqual(
            _termination_status(position, len(cycle) * 4, None),
            "fivefold_repetition",
        )

    def test_no_administrative_ply_cap_leaves_nonterminal_games_running(self):
        position = Position(START_FEN, strict_fen=True)
        moves = ("e2e4", "e7e5", "g1f3", "b8c6", "f1b5")
        for token in moves:
            position.make_move(uci_to_move(position, token))
        self.assertIsNone(_termination_status(position, len(moves), None))

    def test_small_samples_cannot_be_reported_as_calibrated(self):
        pairs = [
            {"games": [{"score_lower": 0.0}, {"score_lower": 0.0}]},
            {"games": [{"score_lower": 0.0}, {"score_lower": 0.0}]},
        ]
        result = summarize_pairs(pairs, seed=9, min_pairs=20)
        self.assertEqual(result["verdict"], "INSUFFICIENT_SAMPLE")


if __name__ == "__main__":
    unittest.main()
