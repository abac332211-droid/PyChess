import tempfile
import unittest
from pathlib import Path

from tools.run_engine_match_baseline import (
    OPENING_LINES,
    fastchess_quote,
    build_fastchess_command,
    default_epd_lines,
    validate_epd_lines,
)


class TestEngineMatchBaselineHarness(unittest.TestCase):
    def test_default_suite_contains_twenty_legal_unique_positions(self):
        lines = default_epd_lines()
        validated = validate_epd_lines(lines)
        self.assertEqual(len(OPENING_LINES), 20)
        self.assertEqual(len(lines), 20)
        self.assertEqual(len(validated), 20)

    def test_epd_validation_rejects_duplicate_and_invalid_positions(self):
        one = default_epd_lines()[0]
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            validate_epd_lines([one, one])
        with self.assertRaises(ValueError):
            validate_epd_lines(["this is not an EPD position"])

    def test_fastchess_values_are_quoted_for_paths_with_spaces(self):
        quoted = fastchess_quote('C:\\Program Files\\PyChess')
        self.assertTrue(quoted.startswith('"'))
        self.assertTrue(quoted.endswith('"'))
        self.assertIn("Program Files", quoted)

    def test_command_pins_fair_shared_engine_settings_and_colour_pairs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            baseline = root / "baseline engine"
            candidate = root / "candidate engine"
            baseline.mkdir()
            candidate.mkdir()
            command = build_fastchess_command(
                fastchess="fastchess",
                python="/usr/bin/python3.12",
                baseline_name="base",
                baseline_dir=baseline,
                candidate_name="candidate",
                candidate_dir=candidate,
                epd_path=root / "openings.epd",
                pgn_path=root / "match.pgn",
                rounds=20,
                nodes_per_move=10000,
                hash_mb=32,
                concurrency=1,
                seed=20261209,
                event="PyChess baseline pilot",
            )
        joined = " ".join(command)
        self.assertEqual(command.count("-engine"), 2)
        self.assertIn("nodes=10000", joined)
        self.assertIn("option.Hash=32", joined)
        self.assertIn("option.Threads=1", joined)
        self.assertIn("option.OwnBook=false", joined)
        self.assertIn("option.Deterministic=true", joined)
        self.assertIn("-repeat", command)
        self.assertIn("-concurrency", command)
        self.assertIn("append=false", command)
        self.assertIn("notation=uci", command)


if __name__ == "__main__":
    unittest.main()
