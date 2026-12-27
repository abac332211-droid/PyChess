from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from tools.search61_resource_policy import (
    FIXED_NODES_PER_MOVE, FIXED_TIME_INCREMENT_MS, FIXED_TIME_MS,
    ResourcePolicyError, validate_engine_limit, validate_fastchess_config,
)


class Search61ResourcePolicyTests(unittest.TestCase):
    def _config(self, candidate_limit, baseline_limit=None):
        baseline_limit = candidate_limit if baseline_limit is None else baseline_limit
        return {
            "engines": [
                {
                    "name": "PyChess-candidate",
                    "limit": copy.deepcopy(candidate_limit),
                    "options": [["Hash", "32"], ["OwnBook", "false"], ["Threads", "1"]],
                },
                {
                    "name": "PyChess-baseline",
                    "limit": copy.deepcopy(baseline_limit),
                    "options": [["Hash", "32"], ["OwnBook", "false"], ["Threads", "1"]],
                },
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

    def _direct_command(self, mode):
        candidate = ["-engine", "cmd=python", 'args="engine.py"', "dir=candidate", "name=PyChess-candidate"]
        baseline = ["-engine", "cmd=python", 'args="engine.py"', "dir=baseline", "name=PyChess-baseline"]
        if mode == "fixed_nodes":
            candidate.append("nodes=100000")
            baseline.append("nodes=100000")
            each = ["-each", "option.Hash=32", "option.OwnBook=false", "option.Threads=1", "-concurrency", "1"]
        else:
            each = ["-each", "tc=10+1", "option.Hash=32", "option.OwnBook=false", "option.Threads=1", "-concurrency", "1"]
        return ["fastchess", *candidate, *baseline, *each]

    def test_final_config_validator_accepts_both_pinned_modes(self):
        nodes = self._config({"nodes": FIXED_NODES_PER_MOVE, "plies": 0})
        timed = self._config({
            "nodes": 0, "plies": 0,
            "tc": {"time": FIXED_TIME_MS, "increment": FIXED_TIME_INCREMENT_MS,
                   "fixed_time": 0, "moves": 0, "timemargin": 0},
        })
        from tools.search61_resource_policy import validate_final_fastchess_config
        self.assertEqual(validate_final_fastchess_config(nodes), "fixed_nodes")
        self.assertEqual(validate_final_fastchess_config(timed), "fixed_time")

    def test_final_config_validator_rejects_option_mutation(self):
        from tools.search61_resource_policy import validate_final_fastchess_config
        config = self._config({"nodes": FIXED_NODES_PER_MOVE, "plies": 0})
        for engine in config["engines"]:
            engine["options"] = [["Hash", "64"], ["OwnBook", "false"], ["Threads", "1"]]
        with self.assertRaisesRegex(ResourcePolicyError, "UCI resource options"):
            validate_final_fastchess_config(config)

    def test_direct_fastchess_command_validator_accepts_pinned_modes(self):
        from tools.search61_resource_policy import validate_fastchess_command
        self.assertEqual(validate_fastchess_command(self._direct_command("fixed_nodes")), "fixed_nodes")
        self.assertEqual(validate_fastchess_command(self._direct_command("fixed_time")), "fixed_time")

    def test_direct_fastchess_command_validator_rejects_mixed_resources(self):
        from tools.search61_resource_policy import validate_fastchess_command
        command = self._direct_command("fixed_nodes")
        command[command.index("nodes=100000")] = "nodes=99999"
        with self.assertRaisesRegex(ResourcePolicyError, "unequal"):
            validate_fastchess_command(command)
        command = self._direct_command("fixed_nodes")
        command.extend(["tc=10+1"])
        with self.assertRaisesRegex(ResourcePolicyError, "competing clock"):
            validate_fastchess_command(command)




    def test_final_config_rejects_changed_concurrency_or_forced_concurrency(self):
        from tools.search61_resource_policy import validate_final_fastchess_config
        for change in ({"concurrency": 2}, {"force_concurrency": True}):
            config = self._config({"nodes": FIXED_NODES_PER_MOVE, "plies": 0})
            config.update(change)
            with self.subTest(change=change):
                with self.assertRaises(ResourcePolicyError):
                    validate_final_fastchess_config(config)

    def test_direct_cli_rejects_common_scope_node_limit(self):
        from tools.search61_resource_policy import validate_fastchess_command
        command = self._direct_command("fixed_time") + ["nodes=100000"]
        with self.assertRaisesRegex(ResourcePolicyError, "common competing"):
            validate_fastchess_command(command)

    def test_config_cli_rejects_late_resource_override(self):
        from tools.search61_resource_policy import validate_fastchess_launch
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "config.json"
            path.write_text(json.dumps(self._config({"nodes": FIXED_NODES_PER_MOVE, "plies": 0})), encoding="utf-8")
            command = ["fastchess", "-config", f"file={path}", "nodes=1000"]
            with self.assertRaisesRegex(ResourcePolicyError, "unapproved CLI override"):
                validate_fastchess_launch(command, cwd=temporary)



    def test_final_config_rejects_candidate_baseline_order_swap(self):
        from tools.search61_resource_policy import validate_final_fastchess_config
        config = self._config({"nodes": FIXED_NODES_PER_MOVE, "plies": 0})
        config["engines"].reverse()
        with self.assertRaisesRegex(ResourcePolicyError, "engine order"):
            validate_final_fastchess_config(config)



    def test_final_policy_rejects_secondary_st_depth_and_plies_limits(self):
        from tools.search61_resource_policy import validate_fastchess_command, validate_final_fastchess_config
        for key in ("st", "depth", "plies"):
            with self.subTest(key=key):
                command = self._direct_command("fixed_nodes") + [f"{key}=10"]
                with self.assertRaises(ResourcePolicyError):
                    validate_fastchess_command(command)
                config = self._config({"nodes": FIXED_NODES_PER_MOVE, "plies": 0})
                config[key] = 10
                with self.assertRaises(ResourcePolicyError):
                    validate_final_fastchess_config(config)

if __name__ == "__main__":
    unittest.main()
