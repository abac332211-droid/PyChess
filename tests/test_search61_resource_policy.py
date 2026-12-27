from __future__ import annotations

import copy
import unittest

from tools.search61_resource_policy import (
    FIXED_NODES_PER_MOVE, FIXED_TIME_INCREMENT_MS, FIXED_TIME_MS,
    ResourcePolicyError, validate_engine_limit, validate_fastchess_config,
)


class Search61ResourcePolicyTests(unittest.TestCase):
    def _config(self, candidate_limit, baseline_limit=None):
        baseline_limit = candidate_limit if baseline_limit is None else baseline_limit
        return {
            "engines": [
                {"name": "PyChess-candidate", "limit": copy.deepcopy(candidate_limit)},
                {"name": "PyChess-baseline", "limit": copy.deepcopy(baseline_limit)},
            ],
            "concurrency": 1,
        }

    def test_fixed_nodes_accepts_nodes_only(self):
        limit = {"nodes": FIXED_NODES_PER_MOVE, "plies": 0}
        self.assertEqual(validate_engine_limit(limit, "fixed_nodes"), ("fixed_nodes", FIXED_NODES_PER_MOVE, 0))
        validate_fastchess_config(self._config(limit), "fixed_nodes")

    def test_fixed_nodes_rejects_competing_clock_fields(self):
        for key, value in (
            ("tc", {"time": FIXED_TIME_MS, "increment": FIXED_TIME_INCREMENT_MS}),
            ("wtime", 11000), ("btime", 11000), ("movetime", 10000),
            ("time", 10000), ("movestogo", 10),
        ):
            with self.subTest(key=key):
                with self.assertRaises(ResourcePolicyError):
                    validate_engine_limit({"nodes": FIXED_NODES_PER_MOVE, "plies": 0, key: value}, "fixed_nodes")

    def test_fixed_time_accepts_time_only_with_zero_nodes(self):
        limit = {
            "nodes": 0, "plies": 0,
            "tc": {"time": FIXED_TIME_MS, "increment": FIXED_TIME_INCREMENT_MS,
                   "fixed_time": 0, "moves": 0, "timemargin": 0},
        }
        self.assertEqual(
            validate_engine_limit(limit, "fixed_time"),
            ("fixed_time", 0, FIXED_TIME_MS, FIXED_TIME_INCREMENT_MS),
        )
        validate_fastchess_config(self._config(limit), "fixed_time")

    def test_fixed_time_rejects_competing_node_limit_or_changed_clock(self):
        good_tc = {"time": FIXED_TIME_MS, "increment": FIXED_TIME_INCREMENT_MS}
        for bad in (
            {"nodes": FIXED_NODES_PER_MOVE, "plies": 0, "tc": good_tc},
            {"nodes": 0, "plies": 0, "tc": {"time": 9000, "increment": FIXED_TIME_INCREMENT_MS}},
            {"nodes": 0, "plies": 0, "tc": good_tc, "movetime": 9000},
        ):
            with self.subTest(limit=bad):
                with self.assertRaises(ResourcePolicyError):
                    validate_engine_limit(bad, "fixed_time")

    def test_candidate_and_baseline_resource_mismatch_is_rejected(self):
        candidate = {"nodes": FIXED_NODES_PER_MOVE, "plies": 0}
        baseline = {"nodes": FIXED_NODES_PER_MOVE - 1, "plies": 0}
        with self.assertRaises(ResourcePolicyError):
            validate_fastchess_config(self._config(candidate, baseline), "fixed_nodes")

    def test_unknown_resource_mode_is_rejected(self):
        with self.assertRaises(ResourcePolicyError):
            validate_engine_limit({"nodes": FIXED_NODES_PER_MOVE}, "automatic")


if __name__ == "__main__":
    unittest.main()
