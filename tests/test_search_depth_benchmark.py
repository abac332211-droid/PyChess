import unittest

from tools.benchmark_search_depth import load_positions, make_summary, parse_info_line, run_trial
from tools.benchmark_quiescence_ab import percentages
from tools.benchmark_quiescence_full_search_ab import (
    compare_pair,
    is_completed_requested_trial,
    make_effective_settings,
    summary_rows,
)



def full_search_trial(mode="legacy", requested_depth=8, actual_depth=None, repetition=1):
    actual_depth = requested_depth if actual_depth is None else actual_depth
    fen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
    return {
        "mode": mode,
        "position": "opening-start",
        "fen": fen,
        "depth": requested_depth,
        "requested_depth": requested_depth,
        "actual_completed_depth": actual_depth,
        "completed_requested_depth": actual_depth == requested_depth,
        "best_move": "e2e4",
        "score": 25,
        "pv": ["e2e4", "e7e5"],
        "nodes": 1234,
        "elapsed_seconds": 2.0,
        "nps": 617.0,
        "timeout_seconds": 120.0,
        "hash_mb": 32,
        "threads": 1,
        "multipv": 1,
        "silent": False,
        "effective_settings": make_effective_settings(fen, requested_depth, 120.0, 32),
        "position_restored": True,
        "worker_exit_code": 0,
        "error": None,
        "repetition": repetition,
    }


class SearchDepthBenchmarkTests(unittest.TestCase):
    def test_info_parser_records_nodes_nps_time_score_and_pv(self):
        parsed = parse_info_line(
            "info depth 8 multipv 2 score cp -34 nodes 12345 nps 67890 time 182 pv e2e4 e7e5 g1f3"
        )
        self.assertEqual(parsed, {
            "depth": 8,
            "multipv": 2,
            "score": {"kind": "cp", "value": -34},
            "nodes": 12345,
            "nps": 67890,
            "time_ms": 182,
            "pv": ["e2e4", "e7e5", "g1f3"],
        })

    def test_info_parser_handles_mate_and_rejects_malformed_lines(self):
        parsed = parse_info_line("info depth 7 score mate -3 nodes 90 nps 900 time 100 pv e2e4")
        self.assertEqual(parsed["score"], {"kind": "mate", "value": -3})
        self.assertIsNone(parse_info_line("bestmove e2e4"))
        self.assertIsNone(parse_info_line("info depth nope score cp 2 pv e2e4"))

    def test_default_corpus_has_a_high_branching_multipv_case(self):
        positions = load_positions(None)
        self.assertEqual({item["name"] for item in positions}, {
            "opening-start", "kiwipete-middlegame"
        })
        middle = next(item for item in positions if item["name"] == "kiwipete-middlegame")
        self.assertEqual(middle["square"], "f3")
        self.assertGreaterEqual(middle["legal_root_move_count"], 8)
        self.assertEqual(len(middle["root_moves"]), middle["legal_root_move_count"])

    def test_live_uci_reaches_depth_eight_for_best_and_small_multipv(self):
        case = next(
            item for item in load_positions(None)
            if item["name"] == "opening-start"
        )
        for mode in ("best", "multipv"):
            with self.subTest(mode=mode):
                result = run_trial(
                    case, mode, depth=8, repetition=1,
                    timeout_seconds=45.0, hash_mb=32,
                )
                self.assertTrue(result["completed"], result)
                self.assertEqual(result["requested_depth"], 8)
                self.assertEqual(result["actual_depth"], 8)
                self.assertIsNone(result["error"])
                if mode == "multipv":
                    self.assertEqual(result["multipv"], 2)
                    self.assertEqual(result["completed_multipv_lines"], 2)

    def test_quiescence_percentage_metrics_are_named_and_guard_invalid_times(self):
        result = percentages(10.0, 8.0)
        self.assertEqual(result["elapsed_time_reduction_percent"], 20.0)
        self.assertEqual(result["speedup_increase_percent"], 25.0)
        self.assertEqual(result["percentage_status"], "valid")

        for invalid in (0.0, -1.0, float("inf"), float("nan")):
            with self.subTest(invalid=invalid):
                guarded = percentages(10.0, invalid)
                self.assertIsNone(guarded["elapsed_time_reduction_percent"])
                self.assertIsNone(guarded["speedup_increase_percent"])
                self.assertNotEqual(guarded["percentage_status"], "valid")

    def test_full_search_pair_does_not_promote_lower_depth_to_requested_depth(self):
        legacy = full_search_trial("legacy", requested_depth=8, actual_depth=6)
        reused = full_search_trial("reused", requested_depth=8, actual_depth=6)
        comparison = compare_pair(legacy, reused)
        self.assertTrue(comparison["comparison_at_same_completed_depth"])
        self.assertTrue(comparison["all_search_outputs_equal_at_same_completed_depth"])
        self.assertTrue(comparison["nodes_equal_at_same_completed_depth"])
        self.assertFalse(comparison["full_requested_depth_pair_completed"])

        legacy["actual_completed_depth"] = 8
        reused["actual_completed_depth"] = 8
        legacy["completed_requested_depth"] = True
        reused["completed_requested_depth"] = True
        legacy["effective_settings"] = make_effective_settings(legacy["fen"], 8, 120.0, 32)
        reused["effective_settings"] = make_effective_settings(reused["fen"], 8, 120.0, 32)
        comparison = compare_pair(legacy, reused)
        self.assertTrue(comparison["full_requested_depth_pair_completed"])

    def test_full_search_pair_explicitly_detects_nodes_mismatch(self):
        legacy = full_search_trial("legacy")
        reused = full_search_trial("reused")
        reused["nodes"] += 1
        comparison = compare_pair(legacy, reused)
        self.assertTrue(comparison["comparison_at_same_completed_depth"])
        self.assertFalse(comparison["nodes_equal_at_same_completed_depth"])
        self.assertFalse(comparison["all_search_outputs_equal_at_same_completed_depth"])

    def test_error_invalidates_requested_depth_even_when_flag_is_true(self):
        legacy = full_search_trial("legacy")
        reused = full_search_trial("reused")
        legacy["error"] = "position state was not restored after search"
        legacy["completed_requested_depth"] = True
        self.assertFalse(is_completed_requested_trial(legacy))
        comparison = compare_pair(legacy, reused)
        self.assertFalse(comparison["legacy_completed_requested_depth"])
        self.assertFalse(comparison["comparison_at_same_completed_depth"])
        self.assertFalse(comparison["full_requested_depth_pair_completed"])

    def test_summary_excludes_error_rows_even_when_completed_flag_is_true(self):
        valid = full_search_trial("legacy", repetition=1)
        invalid = full_search_trial("legacy", repetition=2)
        invalid["error"] = "worker returned invalid state"
        invalid["completed_requested_depth"] = True
        summary = summary_rows([valid, invalid])
        self.assertEqual(len(summary), 1)
        self.assertEqual(summary[0]["completed_requested_depth_trials"], 1)
        self.assertEqual(len(summary[0]["incomplete_trials"]), 1)
        self.assertEqual(
            summary[0]["incomplete_trials"][0]["error"],
            "worker returned invalid state",
        )

    def test_summary_excludes_invalid_measurements(self):
        invalid = full_search_trial("legacy")
        invalid["score"] = float("nan")
        self.assertFalse(is_completed_requested_trial(invalid))
        summary = summary_rows([invalid])
        self.assertEqual(summary[0]["completed_requested_depth_trials"], 0)
        self.assertEqual(len(summary[0]["incomplete_trials"]), 1)

    def test_full_search_pair_rejects_different_effective_settings(self):
        legacy = full_search_trial("legacy")
        reused = full_search_trial("reused")
        reused["hash_mb"] = 64
        reused["effective_settings"]["hash_mb"] = 64
        comparison = compare_pair(legacy, reused)
        self.assertFalse(comparison["settings_equal"])
        self.assertIn("hash_mb", comparison["settings_mismatches"])
        self.assertFalse(comparison["comparison_at_same_completed_depth"])
        self.assertFalse(comparison["full_requested_depth_pair_completed"])

    def test_summary_uses_medians_and_reports_incomplete_trials_separately(self):
        results = [
            {"position": "p", "mode": "multipv", "requested_depth": 8, "completed": True,
             "elapsed_seconds": 2.0, "nodes": 100, "nps": 50},
            {"position": "p", "mode": "multipv", "requested_depth": 8, "completed": True,
             "elapsed_seconds": 4.0, "nodes": 200, "nps": 50},
            {"position": "p", "mode": "multipv", "requested_depth": 8, "completed": False,
             "elapsed_seconds": 90.0, "nodes": 300, "nps": 50},
        ]
        summary = make_summary(results)
        self.assertEqual(len(summary), 1)
        self.assertEqual(summary[0]["trials"], 3)
        self.assertEqual(summary[0]["completed_trials"], 2)
        self.assertEqual(summary[0]["median_elapsed_seconds"], 3.0)
        self.assertEqual(summary[0]["median_nodes"], 150)


if __name__ == "__main__":
    unittest.main()
