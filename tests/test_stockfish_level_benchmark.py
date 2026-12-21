import unittest

from tools.benchmark_stockfish_levels import summarize_search_samples


class TestStockfishBenchmarkTelemetry(unittest.TestCase):
    def test_summary_uses_weighted_nps_and_preserves_search_completeness(self):
        result = summarize_search_samples([
            {
                "nodes": 100, "elapsed_ms": 500, "depth": 4,
                "stop_reason": "depth_reached", "multipv_complete": True,
            },
            {
                "nodes": 200, "elapsed_ms": 1000, "depth": 3,
                "stop_reason": "stopped_before_requested_depth", "multipv_complete": False,
            },
        ])
        self.assertEqual(result["search_count"], 2)
        self.assertEqual(result["total_nodes"], 300)
        self.assertEqual(result["total_elapsed_ms"], 1500)
        self.assertEqual(result["weighted_nps"], 200)
        self.assertEqual(result["depth_counts"], {"4": 1, "3": 1})
        self.assertEqual(result["stop_reason_counts"], {
            "depth_reached": 1,
            "stopped_before_requested_depth": 1,
        })
        self.assertEqual(result["multipv_complete_searches"], 1)
        self.assertEqual(result["multipv_incomplete_searches"], 1)

    def test_summary_does_not_invent_missing_node_or_time_counters(self):
        result = summarize_search_samples([
            {"nodes": None, "elapsed_ms": None, "depth": None},
        ])
        self.assertEqual(result["search_count"], 1)
        self.assertEqual(result["node_count_samples"], 0)
        self.assertIsNone(result["total_nodes"])
        self.assertIsNone(result["weighted_nps"])
        self.assertEqual(result["total_elapsed_ms"], 0)


if __name__ == "__main__":
    unittest.main()
