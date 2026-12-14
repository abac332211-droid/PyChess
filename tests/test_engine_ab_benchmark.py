import unittest
from pathlib import Path
import sys

from tools.benchmark_engine_ab import (
    OPENINGS,
    STRENGTH_FILES,
    build_fastchess_command,
    build_opening_epd,
    validate_sha,
)


class TestEngineABBenchmark(unittest.TestCase):
    def test_full_sha_validation_rejects_short_and_non_hex_values(self):
        self.assertEqual(validate_sha("a" * 40), "a" * 40)
        for value in ("a" * 39, "A" * 40, "g" * 40, "main"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    validate_sha(value)

    def test_openings_are_20_unique_legal_epd_positions(self):
        lines, metadata = build_opening_epd()
        self.assertEqual(len(OPENINGS), 20)
        self.assertEqual(len(lines), 20)
        self.assertEqual(len(set(lines)), 20)
        self.assertEqual(len(metadata), 20)
        for line in lines:
            self.assertEqual(len(line.split()), 4)
        self.assertIn("pychess_engine/search.py", STRENGTH_FILES)

    def test_fixed_node_command_applies_equal_budget_and_shared_options(self):
        command = build_fastchess_command(
            Path("/tmp/fastchess"),
            sys.executable,
            Path("/tmp/baseline"),
            Path("/tmp/candidate"),
            Path("/tmp/openings.epd"),
            Path("/tmp/out"),
            mode="fixed_nodes",
            rounds=20,
            nodes_per_move=100_000,
            time_control="2+0.02",
            hash_mb=32,
            elo0=0.0,
            elo1=2.0,
            alpha=0.05,
            beta=0.05,
        )
        self.assertEqual(command.count("-engine"), 2)
        self.assertEqual(command.count("nodes=100000"), 2)
        self.assertIn("option.Hash=32", command)
        self.assertIn("option.OwnBook=false", command)
        self.assertIn("option.Threads=1", command)
        self.assertIn("-sprt", command)
        self.assertNotIn("tc=2+0.02", command)

    def test_fixed_time_command_applies_same_time_control_to_both_engines(self):
        command = build_fastchess_command(
            Path("/tmp/fastchess"),
            sys.executable,
            Path("/tmp/baseline"),
            Path("/tmp/candidate"),
            Path("/tmp/openings.epd"),
            Path("/tmp/out"),
            mode="fixed_time",
            rounds=20,
            nodes_per_move=100_000,
            time_control="10+0.1",
            hash_mb=32,
            elo0=0.0,
            elo1=2.0,
            alpha=0.05,
            beta=0.05,
        )
        self.assertEqual(command.count("-engine"), 2)
        self.assertEqual(command.count("tc=10+0.1"), 1)
        self.assertNotIn("nodes=100000", command)
        self.assertIn("option.Hash=32", command)
        self.assertIn("option.OwnBook=false", command)
        self.assertIn("option.Threads=1", command)

    def test_both_engine_roots_are_explicit_and_separate(self):
        command = build_fastchess_command(
            Path("/tmp/fastchess"),
            sys.executable,
            Path("/tmp/baseline"),
            Path("/tmp/candidate"),
            Path("/tmp/openings.epd"),
            Path("/tmp/out"),
            mode="fixed_nodes",
            rounds=20,
            nodes_per_move=50_000,
            time_control="2+0.02",
            hash_mb=16,
            elo0=0.0,
            elo1=1.0,
            alpha=0.05,
            beta=0.05,
        )
        baseline_index = command.index("dir=/tmp/baseline")
        candidate_index = command.index("dir=/tmp/candidate")
        self.assertLess(baseline_index, candidate_index)
        self.assertNotEqual(command[baseline_index], command[candidate_index])


if __name__ == "__main__":
    unittest.main()
