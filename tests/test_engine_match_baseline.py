import tempfile
import unittest
from pathlib import Path

import chess
import chess.pgn

from tools.run_engine_match_baseline import (
    OPENING_LINES,
    fastchess_arg_value,
    build_fastchess_command,
    default_epd_lines,
    validate_epd_lines,
    validate_fastchess_warnings,
    validate_match_pgn,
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

    def test_fastchess_argv_keeps_paths_with_spaces_as_one_raw_value(self):
        path = 'C:\\Program Files\\PyChess'
        self.assertEqual(fastchess_arg_value(path), path)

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
        event_index = command.index("-event")
        self.assertEqual(command[event_index + 1], "PyChess baseline pilot")


    def test_command_does_not_use_strict_all_warnings_fatal_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            baseline = root / "baseline"
            candidate = root / "candidate"
            baseline.mkdir()
            candidate.mkdir()
            command = build_fastchess_command(
                fastchess="fastchess",
                python="/usr/bin/python3.12",
                baseline_name="baseline-engine",
                baseline_dir=baseline,
                candidate_name="candidate-engine",
                candidate_dir=candidate,
                epd_path=root / "openings.epd",
                pgn_path=root / "match.pgn",
                rounds=1,
                nodes_per_move=10000,
                hash_mb=32,
                concurrency=1,
                seed=20261209,
                event="PV warning policy test",
            )
        self.assertNotIn("-strict", command)

    def test_only_known_baseline_pv_repetition_warning_is_allowed(self):
        baseline = "PyChess-baseline-ba76826"
        warning = (
            "Warning; PV continues after threefold repetition - "
            f"move f7e7 from {baseline}"
        )
        result = validate_fastchess_warnings(
            warning + "\n", "", baseline_name=baseline
        )
        self.assertEqual(result["accepted_count"], 1)
        self.assertEqual(result["accepted"][0]["engine"], baseline)
        self.assertEqual(result["accepted"][0]["move"], "f7e7")

    def test_unknown_or_candidate_repetition_warnings_are_rejected(self):
        baseline = "PyChess-baseline-ba76826"
        candidate = "PyChess-candidate-1234567"
        with self.assertRaisesRegex(ValueError, "Unapproved"):
            validate_fastchess_warnings(
                "Warning; unexpected condition\n", "", baseline_name=baseline
            )
        candidate_warning = (
            "Warning; PV continues after threefold repetition - "
            f"move f7e7 from {candidate}"
        )
        with self.assertRaisesRegex(ValueError, "not from the pinned baseline"):
            validate_fastchess_warnings(
                candidate_warning, "", baseline_name=baseline
            )

    def test_pgn_validation_requires_complete_two_colour_pair_and_scores_candidate(self):
        fen, _epd = validate_epd_lines([default_epd_lines()[0]])[0]
        board = chess.Board(fen)

        with tempfile.TemporaryDirectory() as directory:
            pgn_path = Path(directory) / "paired.pgn"
            with pgn_path.open("w", encoding="utf-8") as handle:
                game = chess.pgn.Game()
                game.setup(board)
                game.headers["White"] = "Baseline"
                game.headers["Black"] = "Candidate"
                game.headers["Result"] = "1-0"
                game.add_main_variation(next(iter(board.legal_moves)))
                print(game, file=handle, end="\n\n")

                game = chess.pgn.Game()
                game.setup(board)
                game.headers["White"] = "Candidate"
                game.headers["Black"] = "Baseline"
                game.headers["Result"] = "1-0"
                game.add_main_variation(next(iter(board.legal_moves)))
                print(game, file=handle, end="\n\n")

            summary = validate_match_pgn(
                pgn_path,
                baseline_name="Baseline",
                candidate_name="Candidate",
                expected_fens={fen},
                expected_games=2,
            )
            self.assertEqual(summary["completed_games"], 2)
            self.assertEqual(summary["paired_openings"], 1)
            self.assertEqual(summary["candidate_wins"], 1)
            self.assertEqual(summary["candidate_losses"], 1)
            self.assertEqual(summary["draws"], 0)
            self.assertEqual(summary["candidate_score_percent"], 50.0)

    def test_pgn_validation_rejects_games_without_moves(self):
        fen, _epd = validate_epd_lines([default_epd_lines()[0]])[0]
        board = chess.Board(fen)
        with tempfile.TemporaryDirectory() as directory:
            pgn_path = Path(directory) / "empty-games.pgn"
            with pgn_path.open("w", encoding="utf-8") as handle:
                for white, black in (("Baseline", "Candidate"), ("Candidate", "Baseline")):
                    game = chess.pgn.Game()
                    game.setup(board)
                    game.headers["White"] = white
                    game.headers["Black"] = black
                    game.headers["Result"] = "1-0"
                    print(game, file=handle, end="\\n\\n")
            with self.assertRaisesRegex(ValueError, "contains no moves"):
                validate_match_pgn(
                    pgn_path,
                    baseline_name="Baseline",
                    candidate_name="Candidate",
                    expected_fens={fen},
                    expected_games=2,
                )

    def test_pgn_validation_rejects_unpaired_colours_and_incomplete_games(self):
        fen, _epd = validate_epd_lines([default_epd_lines()[0]])[0]
        board = chess.Board(fen)

        with tempfile.TemporaryDirectory() as directory:
            pgn_path = Path(directory) / "unpaired.pgn"
            with pgn_path.open("w", encoding="utf-8") as handle:
                for _ in range(2):
                    game = chess.pgn.Game()
                    game.setup(board)
                    game.headers["White"] = "Baseline"
                    game.headers["Black"] = "Candidate"
                    game.headers["Result"] = "1-0"
                    game.add_main_variation(next(iter(board.legal_moves)))
                    print(game, file=handle, end="\n\n")

            with self.assertRaisesRegex(ValueError, "colour assignments"):
                validate_match_pgn(
                    pgn_path,
                    baseline_name="Baseline",
                    candidate_name="Candidate",
                    expected_fens={fen},
                    expected_games=2,
                )

            with self.assertRaisesRegex(ValueError, "Expected 4 completed"):
                validate_match_pgn(
                    pgn_path,
                    baseline_name="Baseline",
                    candidate_name="Candidate",
                    expected_fens={fen},
                    expected_games=4,
                )


if __name__ == "__main__":
    unittest.main()
