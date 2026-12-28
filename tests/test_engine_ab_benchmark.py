import hashlib
import json
import subprocess
from pathlib import Path
import sys
import tempfile
import unittest

import chess

from tools.benchmark_engine_ab import (
    DEFAULT_BASELINE_SHA,
    EXPECTED_BASELINE_SHA,
    MODE_TIMEOUT_MINUTES,
    DEFAULT_OPENING_SEED,
    DECISION_FILES,
    OPENINGS,
    OPENING_VARIANTS_PER_FAMILY,
    MAX_MOVES,
    add_verified_worktree,
    build_fastchess_command,
    build_opening_epd,
    remove_engine_worktrees,
    is_valid_maxmoves_adjudication,
    parse_sprt_summary,
    summarize_strength_status,
    is_fastchess_insufficient_material,
    validate_replayed_game_outcome,
    validate_fastchess_result,
    validate_sha,
    validate_baseline_sha,
    validate_candidate_identity,
    resolve_mode_timeout_minutes,
    summarize_mode_strength_status,
    is_mode_strength_eligible,
    build_evidence_manifest,
    write_final_evidence_manifest,
)


class TestEngineABBenchmark(unittest.TestCase):
    def test_full_sha_validation_rejects_short_and_non_hex_values(self):
        self.assertEqual(validate_sha("a" * 40), "a" * 40)
        for value in ("a" * 39, "A" * 40, "g" * 40, "main"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    validate_sha(value)

    def test_baseline_is_pinned_to_the_current_pr_base(self):
        self.assertEqual(DEFAULT_BASELINE_SHA, EXPECTED_BASELINE_SHA)
        self.assertEqual(
            validate_baseline_sha("46fb08640ad8aeb71535875b72ebea3f18b9b24b"),
            EXPECTED_BASELINE_SHA,
        )
        with self.assertRaises(ValueError):
            validate_baseline_sha("93b708047d84b58118b005876bbdef5f407c919a")

    def test_candidate_identity_requires_explicit_sha_and_exact_checkout_head(self):
        candidate = "a" * 40
        self.assertEqual(validate_candidate_identity(candidate, candidate, candidate), candidate)
        with self.assertRaises(ValueError):
            validate_candidate_identity(candidate, "b" * 40, candidate)
        with self.assertRaises(ValueError):
            validate_candidate_identity(candidate, candidate, "c" * 40)

    def test_mode_timeouts_preserve_historical_sample_budget(self):
        self.assertEqual(MODE_TIMEOUT_MINUTES, {"fixed_nodes": 285, "fixed_time": 210})
        self.assertEqual(resolve_mode_timeout_minutes("fixed_nodes"), 285)
        self.assertEqual(resolve_mode_timeout_minutes("fixed_time"), 210)
        self.assertEqual(resolve_mode_timeout_minutes("fixed_time", 285), 285)
        for mode, minutes in (
            ("fixed_nodes", 284),
            ("fixed_time", 209),
            ("fixed_nodes", 286),
            ("unknown", 210),
            ("fixed_nodes", True),
        ):
            with self.subTest(mode=mode, minutes=minutes):
                with self.assertRaises(ValueError):
                    resolve_mode_timeout_minutes(mode, minutes)

    def test_single_mode_status_is_explicitly_not_both_mode_acceptance(self):
        experiment = {"sprt": {"decision": "h1_accepted"}}
        self.assertEqual(
            summarize_mode_strength_status(
                "fixed_nodes", experiment, True,
                smoke_test=False, decision_logic_changed=True, rounds=100,
            ),
            "candidate_h1_accepted_in_fixed_nodes_only",
        )
        self.assertTrue(is_mode_strength_eligible(
            experiment, True, smoke_test=False, decision_logic_changed=True, rounds=100
        ))
        self.assertFalse(is_mode_strength_eligible(
            experiment, False, smoke_test=False, decision_logic_changed=True, rounds=100
        ))
        self.assertFalse(is_mode_strength_eligible(
            experiment, True, smoke_test=True, decision_logic_changed=True, rounds=100
        ))
        self.assertEqual(
            summarize_mode_strength_status(
                "fixed_time", experiment, False,
                smoke_test=False, decision_logic_changed=True, rounds=100,
            ),
            "not_evaluable_invalid_measurement",
        )

    def test_evidence_manifest_hashes_files_and_marks_missing_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            payload = b"raw evidence\n"
            (root / "events.ndjson").write_bytes(payload)
            manifest = build_evidence_manifest(root)
            self.assertEqual(manifest["events.ndjson"]["present"], True)
            self.assertEqual(manifest["events.ndjson"]["size_bytes"], len(payload))
            self.assertEqual(
                manifest["events.ndjson"]["sha256"],
                __import__("hashlib").sha256(payload).hexdigest(),
            )
            self.assertEqual(manifest["games.pgn"]["present"], False)

    def test_both_engine_revisions_use_clean_exact_sha_worktrees(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            repository = root / "repository"
            repository.mkdir()
            subprocess.run(["git", "init", str(repository)], check=True, capture_output=True, text=True)

            def git(*args):
                result = subprocess.run(
                    ["git", *args], cwd=repository, check=True,
                    capture_output=True, text=True,
                )
                return result.stdout.strip()

            git("config", "user.name", "PyChess tests")
            git("config", "user.email", "pychess-tests@example.invalid")
            (repository / "engine.py").write_text('ENGINE_REVISION = "baseline"', encoding="utf-8")
            git("add", "engine.py")
            git("commit", "-m", "baseline engine")
            baseline_sha = git("rev-parse", "HEAD")

            (repository / "engine.py").write_text('ENGINE_REVISION = "candidate"', encoding="utf-8")
            git("commit", "-am", "candidate engine")
            candidate_sha = git("rev-parse", "HEAD")

            # This file exists only in the caller checkout and must not leak into
            # either engine process through its working directory.
            (repository / "sitecustomize.py").write_text(
                "raise RuntimeError('untracked checkout contamination')", encoding="utf-8"
            )
            worktree_root = root / "worktrees"
            worktree_root.mkdir()
            baseline_dir = worktree_root / "baseline"
            candidate_dir = worktree_root / "candidate"
            worktrees = []
            try:
                baseline = add_verified_worktree(baseline_dir, baseline_sha, repository=repository)
                worktrees.append(baseline)
                candidate = add_verified_worktree(candidate_dir, candidate_sha, repository=repository)
                worktrees.append(candidate)

                self.assertNotEqual(baseline, candidate)
                self.assertNotEqual(baseline, repository)
                self.assertNotEqual(candidate, repository)
                self.assertEqual(git("-C", str(baseline), "rev-parse", "HEAD"), baseline_sha)
                self.assertEqual(git("-C", str(candidate), "rev-parse", "HEAD"), candidate_sha)
                self.assertIn('"baseline"', (baseline / "engine.py").read_text(encoding="utf-8"))
                self.assertIn('"candidate"', (candidate / "engine.py").read_text(encoding="utf-8"))
                self.assertFalse((baseline / "sitecustomize.py").exists())
                self.assertFalse((candidate / "sitecustomize.py").exists())
                self.assertTrue((repository / "sitecustomize.py").is_file())
                self.assertEqual(git("-C", str(baseline), "status", "--porcelain"), "")
                self.assertEqual(git("-C", str(candidate), "status", "--porcelain"), "")
            finally:
                cleanup_warnings = remove_engine_worktrees(worktrees, repository=repository)
                self.assertEqual(cleanup_warnings, [])
            self.assertFalse(baseline_dir.exists())
            self.assertFalse(candidate_dir.exists())


    def test_move_generation_changes_are_counted_as_decision_changes(self):
        self.assertIn("pychess_engine/position.py", DECISION_FILES)
        self.assertIn("pychess_engine/search.py", DECISION_FILES)

    def test_openings_are_320_unique_legal_and_deterministic(self):
        lines, metadata = build_opening_epd(DEFAULT_OPENING_SEED)
        again, again_metadata = build_opening_epd(DEFAULT_OPENING_SEED)
        expected = len(OPENINGS) * OPENING_VARIANTS_PER_FAMILY
        self.assertEqual(expected, 320)
        self.assertEqual(len(lines), expected)
        self.assertEqual(len(set(lines)), expected)
        self.assertEqual(lines, again)
        self.assertEqual(metadata, again_metadata)
        self.assertEqual(len(metadata), expected)
        self.assertTrue(all(len(line.split()) == 4 for line in lines))
        self.assertEqual(len({item["opening_family"] for item in metadata}), len(OPENINGS))
        for item in metadata:
            board = chess.Board(item["fen"])
            self.assertTrue(board.is_valid(), item["name"])
            self.assertFalse(board.is_game_over(claim_draw=True), item["name"])

    def test_opening_seed_changes_variant_set(self):
        first, _ = build_opening_epd(101)
        second, _ = build_opening_epd(102)
        self.assertEqual(len(first), 320)
        self.assertEqual(len(second), 320)
        self.assertNotEqual(first, second)

    def test_fixed_nodes_command_puts_candidate_first_and_uses_seeded_protocol(self):
        command = build_fastchess_command(
            Path("/tmp/fastchess"), sys.executable,
            Path("/tmp/baseline"), Path("/tmp/candidate"),
            Path("/tmp/openings.epd"), Path("/tmp/out"),
            mode="fixed_nodes", rounds=20, nodes_per_move=100_000,
            time_control="10+0.1", hash_mb=32, elo0=0.0, elo1=2.0,
            alpha=0.05, beta=0.05, opening_seed=1234,
        )
        self.assertEqual(command.count("-engine"), 2)
        self.assertEqual(command.count("nodes=100000"), 2)
        self.assertLess(command.index("dir=/tmp/candidate"), command.index("dir=/tmp/baseline"))
        self.assertIn("option.Hash=32", command)
        self.assertIn("option.OwnBook=false", command)
        self.assertIn("option.Threads=1", command)
        self.assertNotIn("-strict", command)
        self.assertIn("-maxmoves", command)
        self.assertEqual(command[command.index("-maxmoves") + 1], str(MAX_MOVES))
        self.assertIn("order=random", command)
        self.assertEqual(command[command.index("-srand") + 1], "1234")
        self.assertIn("-sprt", command)
        self.assertNotIn("tc=10+0.1", command)

    def test_fixed_time_command_applies_equal_safe_time_control(self):
        command = build_fastchess_command(
            Path("/tmp/fastchess"), sys.executable,
            Path("/tmp/baseline"), Path("/tmp/candidate"),
            Path("/tmp/openings.epd"), Path("/tmp/out"),
            mode="fixed_time", rounds=20, nodes_per_move=100_000,
            time_control="10+1", hash_mb=32, elo0=0.0, elo1=2.0,
            alpha=0.05, beta=0.05,
        )
        self.assertEqual(command.count("-engine"), 2)
        self.assertEqual(command.count("tc=10+1"), 1)
        self.assertNotIn("nodes=100000", command)
        self.assertLess(command.index("dir=/tmp/candidate"), command.index("dir=/tmp/baseline"))
        self.assertNotIn("-strict", command)

    def test_sprt_parser_distinguishes_hypothesis_boundaries(self):
        self.assertEqual(parse_sprt_summary("LLR: 3.00 (+3.2%) (-2.94, 2.94) [0.00, 2.00]")["decision"], "h1_accepted")
        self.assertEqual(parse_sprt_summary("LLR: -3.00 (-3.2%) (-2.94, 2.94) [0.00, 2.00]")["decision"], "h0_accepted")
        self.assertEqual(parse_sprt_summary("LLR: 0.01 (+0.0%) (-2.94, 2.94) [0.00, 2.00]")["decision"], "inconclusive")
        self.assertEqual(parse_sprt_summary("no summary")["decision"], "unavailable")
        self.assertEqual(parse_sprt_summary("LLR: nan (x) (-2.94, 2.94)")["decision"], "inconclusive")

    def test_invalid_measurement_suppresses_any_sprt_strength_claim(self):
        experiments = {
            "fixed_nodes": {"sprt": {"decision": "h1_accepted"}},
            "fixed_time": {"sprt": {"decision": "h1_accepted"}},
        }
        self.assertEqual(
            summarize_strength_status(experiments, measurement_valid=False, smoke_test=False, decision_logic_changed=True, rounds=100),
            "not_evaluable_invalid_measurement",
        )

    def test_strength_summary_requires_valid_both_modes(self):
        experiments = {
            "fixed_nodes": {"sprt": {"decision": "h1_accepted"}},
            "fixed_time": {"sprt": {"decision": "h1_accepted"}},
        }
        self.assertEqual(
            summarize_strength_status(experiments, measurement_valid=True, smoke_test=False, decision_logic_changed=True, rounds=100),
            "candidate_h1_accepted_in_both_modes",
        )
    def test_sprt_parser_uses_last_summary_not_intermediate_summary(self):
        stdout = "\n".join([
            "LLR: -3.00 (-3.2%) (-2.94, 2.94) [0.00, 2.00]",
            "ongoing match output",
            "LLR: 0.01 (+0.0%) (-2.94, 2.94) [0.00, 2.00]",
            "LLR: 3.10 (+3.3%) (-2.94, 2.94) [0.00, 2.00]",
        ])
        result = parse_sprt_summary(stdout)
        self.assertEqual(result["summary_count"], 3)
        self.assertEqual(result["summary_line"], 4)
        self.assertEqual(result["decision"], "h1_accepted")
        self.assertAlmostEqual(result["llr"], 3.10)

    def test_smoke_run_cannot_issue_strength_conclusion(self):
        experiments = {
            "fixed_nodes": {"sprt": {"decision": "h1_accepted"}},
            "fixed_time": {"sprt": {"decision": "h1_accepted"}},
        }
        self.assertEqual(
            summarize_strength_status(experiments, measurement_valid=True, smoke_test=True, decision_logic_changed=True, rounds=2),
            "not_evaluable_smoke_or_no_engine_change",
        )

    def test_no_decision_logic_change_cannot_issue_strength_conclusion(self):
        experiments = {
            "fixed_nodes": {"sprt": {"decision": "h1_accepted"}},
            "fixed_time": {"sprt": {"decision": "h1_accepted"}},
        }
        self.assertEqual(
            summarize_strength_status(experiments, measurement_valid=True, smoke_test=False, decision_logic_changed=False, rounds=100),
            "not_evaluable_smoke_or_no_engine_change",
        )

    def test_small_manual_run_cannot_issue_strength_conclusion(self):
        experiments = {
            "fixed_nodes": {"sprt": {"decision": "h1_accepted"}},
            "fixed_time": {"sprt": {"decision": "h1_accepted"}},
        }
        self.assertEqual(
            summarize_strength_status(experiments, measurement_valid=True, smoke_test=False, decision_logic_changed=True, rounds=2),
            "not_evaluable_smoke_or_no_engine_change",
        )

    def _write_valid_tournament(
        self, directory: Path, *, termination="normal", rounds=2, warning=False,
        finish_reason="completed", start_fen="4k3/8/8/8/8/8/8/R3K3 w - - 0 1",
        moves=None, result_override=None, reason_override=None,
    ):
        directory.mkdir(parents=True, exist_ok=True)
        if moves is None:
            # The initial position is repeated three times after eight legal king
            # moves, while the rook prevents an insufficient-material draw.
            moves = ("e1f1", "e8f8", "f1e1", "f8e8",
                     "e1f1", "e8f8", "f1e1", "f8e8")
        events = [{
            "event": "tournament_started", "schema": 1, "total_games": rounds * 2,
            "sprt": True, "engines": ["PyChess-candidate", "PyChess-baseline"],
        }]
        pgn_blocks = []
        for round_no in range(1, rounds + 1):
            first_id, second_id = round_no * 2 - 1, round_no * 2
            pair = [
                (first_id, "PyChess-candidate", "PyChess-baseline"),
                (second_id, "PyChess-baseline", "PyChess-candidate"),
            ]
            for game_id, white, black in pair:
                events.append({
                    "event": "game_started", "game": game_id, "round": round_no,
                    "white": white, "black": black, "start_fen": start_fen,
                })
                board = chess.Board(start_fen)
                for ply, token in enumerate(moves, start=1):
                    move = chess.Move.from_uci(token)
                    side = "white" if board.turn == chess.WHITE else "black"
                    engine = white if side == "white" else black
                    self.assertTrue(board.is_legal(move), (game_id, ply, token))
                    board.push(move)
                    events.append({
                        "event": "move", "game": game_id, "ply": ply, "side": side,
                        "engine": engine, "move": token, "legal": True,
                        "fen": board.fen(en_passant="legal"),
                    })
                outcome = board.outcome(claim_draw=True)
                if outcome is None:
                    self.assertIsNotNone(result_override, "non-terminal fixture requires an explicit result override")
                    self.assertIsNotNone(reason_override, "non-terminal fixture requires an explicit reason override")
                    actual_result = result_override
                    actual_reason = reason_override
                elif outcome.winner == chess.WHITE:
                    actual_result = "1-0"
                    actual_reason = "White mates"
                elif outcome.winner == chess.BLACK:
                    actual_result = "0-1"
                    actual_reason = "Black mates"
                else:
                    actual_result = "1/2-1/2"
                    reason_by_termination = {
                        chess.Termination.STALEMATE: "Draw by stalemate",
                        chess.Termination.INSUFFICIENT_MATERIAL: "Draw by insufficient mating material",
                        chess.Termination.SEVENTYFIVE_MOVES: "Draw by fifty moves rule",
                        chess.Termination.FIVEFOLD_REPETITION: "Draw by 3-fold repetition",
                        chess.Termination.FIFTY_MOVES: "Draw by fifty moves rule",
                        chess.Termination.THREEFOLD_REPETITION: "Draw by 3-fold repetition",
                    }
                    actual_reason = reason_by_termination[outcome.termination]
                result = result_override if result_override is not None else actual_result
                reason = reason_override if reason_override is not None else actual_reason
                events.append({
                    "event": "game_finished", "game": game_id, "result": result,
                    "termination": termination, "reason": reason,
                    "plies": len(moves), "pgn_game_id": game_id,
                })
                movetext_tokens = []
                for index, token in enumerate(moves):
                    if index % 2 == 0:
                        movetext_tokens.append(f"{index // 2 + 1}.")
                    movetext_tokens.append(token)
                movetext_tokens.append(result)
                movetext = " ".join(movetext_tokens)
                pgn_blocks.append(
                    f'[Event "synthetic"]\n'
                    f'[Site "?"]\n'
                    f'[Round "{round_no}"]\n'
                    f'[GameId "{game_id}"]\n'
                    f'[White "{white}"]\n'
                    f'[Black "{black}"]\n'
                    f'[Result "{result}"]\n'
                    f'[SetUp "1"]\n'
                    f'[FEN "{start_fen}"]\n'
                    f'[PlyCount "{len(moves)}"]\n'
                    f'[Termination "normal"]\n\n'
                    f'{movetext}\n'
                )
        events.append({
            "event": "tournament_finished", "reason": finish_reason,
            "resumable": finish_reason in ("error", "interrupted"),
        })
        (directory / "events.ndjson").write_text(
            "\n".join(json.dumps(event) for event in events) + "\n", encoding="utf-8"
        )
        (directory / "games.pgn").write_text("\n".join(pgn_blocks), encoding="utf-8")
        if warning:
            (directory / "fastchess.log").write_text(
                "[WARN ] Warning; No info line available to extract score from engine PyChess-baseline\n",
                encoding="utf-8",
            )

    def test_zero_exit_with_time_forfeit_is_invalid(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(directory, termination="time_forfeit")
            result = validate_fastchess_result(
                directory, returncode=0,
                stdout="LLR: 0.01 (+0.0%) (-2.94, 2.94) [0.00, 2.00]\n", stderr="",
            )
            self.assertFalse(result["measurement_valid"])
            self.assertTrue(any("non-normal termination" in error for error in result["validation_errors"]))

    def test_complete_tournament_with_missing_info_warning_is_valid_for_wdl_sprt(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(directory, warning=True)
            result = validate_fastchess_result(
                directory, returncode=0,
                stdout="LLR: 0.01 (+0.0%) (-2.94, 2.94) [0.00, 2.00]\n", stderr="",
            )
            self.assertTrue(result["measurement_valid"], result["validation_errors"])
            self.assertEqual(result["warning_count"], 1)
            self.assertEqual(result["nonfatal_warning_count"], 1)

    def test_unrecognized_fastchess_warning_remains_invalid(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(directory, warning=True)
            (directory / "fastchess.log").write_text(
                "[WARN ] Warning; Engine PyChess-baseline is not responsive\n",
                encoding="utf-8",
            )
            result = validate_fastchess_result(
                directory, returncode=0,
                stdout="LLR: 0.01 (+0.0%) (-2.94, 2.94) [0.00, 2.00]\n", stderr="",
            )
            self.assertFalse(result["measurement_valid"])
            self.assertTrue(any("unrecognized warning" in error for error in result["validation_errors"]))

    def test_unknown_ndjson_event_type_is_invalid(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(directory)
            event_path = directory / "events.ndjson"
            events = [json.loads(line) for line in event_path.read_text(encoding="utf-8").splitlines()]
            events.insert(-1, {"event": "unknown_future_event", "payload": {}})
            event_path.write_text(
                "\n".join(json.dumps(event) for event in events) + "\n",
                encoding="utf-8",
            )

            result = validate_fastchess_result(
                directory, returncode=0,
                stdout="LLR: 0.01 (+0.0%) (-2.94, 2.94) [0.00, 2.00]\n", stderr="",
            )

            self.assertFalse(result["measurement_valid"])
            self.assertEqual(result["validation_status"], "invalid")
            self.assertTrue(any(
                "unknown_future_event" in error and "line" in error
                for error in result["validation_errors"]
            ))

    def test_aborted_game_and_missing_pgn_are_invalid(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(directory)
            event_path = directory / "events.ndjson"
            raw = event_path.read_text(encoding="utf-8")
            raw = raw.replace(
                '{"event": "tournament_finished"',
                '{"event": "game_aborted", "game": 99}\n{"event": "tournament_finished"',
            )
            event_path.write_text(raw, encoding="utf-8")
            (directory / "games.pgn").unlink()
            result = validate_fastchess_result(directory, returncode=0, stdout="", stderr="")
            self.assertFalse(result["measurement_valid"])
            self.assertTrue(any("aborted game" in error for error in result["validation_errors"]))
            self.assertTrue(any("missing or empty" in error for error in result["validation_errors"]))
            self.assertEqual(result["games_cancelled"], 1)
            self.assertEqual(result["cancelled_event_count"], 1)
            self.assertEqual(result["cancelled_game_ids"], [99])
            self.assertEqual(result["games_incomplete"], 0)
            self.assertEqual(result["games_not_started"], 0)
            self.assertEqual(result["tournament_finish_reason"], "completed")

    def test_duplicate_game_aborted_events_keep_unique_game_count_consistent(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(directory)
            event_path = directory / "events.ndjson"
            raw = event_path.read_text(encoding="utf-8")
            duplicate = '{"event": "game_aborted", "game": 99}'
            raw = raw.replace(
                '{"event": "tournament_finished"',
                duplicate + "\n" + duplicate + "\n" + '{"event": "tournament_finished"',
            )
            event_path.write_text(raw, encoding="utf-8")
            result = validate_fastchess_result(directory, returncode=0, stdout="", stderr="")
            self.assertFalse(result["measurement_valid"])
            self.assertTrue(any("duplicate game_aborted IDs" in error for error in result["validation_errors"]))
            self.assertEqual(result["games_cancelled"], 1)
            self.assertEqual(result["cancelled_event_count"], 2)
            self.assertEqual(result["cancelled_game_ids"], [99])

    def test_detached_manifest_contains_sha256_of_final_report(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            (directory / "games.pgn").write_text("raw evidence\n", encoding="utf-8")
            report = directory / "engine-ab-report.json"
            report.write_text('{"final": true}\n', encoding="utf-8")
            manifest_path = write_final_evidence_manifest(directory, report)
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            report_entry = manifest["files"]["engine-ab-report.json"]
            self.assertEqual(report_entry["sha256"], hashlib.sha256(report.read_bytes()).hexdigest())
            self.assertEqual(report_entry["size_bytes"], report.stat().st_size)
            self.assertTrue(manifest["files"]["games.pgn"]["present"])

    def test_incomplete_not_started_and_finish_reason_counts_are_reported(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(directory, rounds=1, finish_reason="error")
            event_path = directory / "events.ndjson"
            events = [json.loads(line) for line in event_path.read_text(encoding="utf-8").splitlines()]
            for event in events:
                if event["event"] == "tournament_started":
                    event["total_games"] = 6
            events = [
                event for event in events
                if not (event["event"] == "game_finished" and event.get("game") == 2)
            ]
            event_path.write_text(
                "\n".join(json.dumps(event) for event in events) + "\n",
                encoding="utf-8",
            )
            result = validate_fastchess_result(
                directory, returncode=1, stdout="", stderr="",
            )
            self.assertFalse(result["measurement_valid"])
            self.assertEqual(result["scheduled_games"], 6)
            self.assertEqual(result["games_started"], 2)
            self.assertEqual(result["games_finished"], 1)
            self.assertEqual(result["games_incomplete"], 1)
            self.assertEqual(result["games_cancelled"], 0)
            self.assertEqual(result["games_not_started"], 4)
            self.assertEqual(result["tournament_finish_reason"], "error")

    def test_finished_game_without_moves_is_invalid(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(directory)
            event_path = directory / "events.ndjson"
            events = [json.loads(line) for line in event_path.read_text().splitlines()]
            events = [event for event in events if not (event["event"] == "move" and event.get("game") == 1)]
            event_path.write_text("\n".join(json.dumps(event) for event in events) + "\n", encoding="utf-8")
            result = validate_fastchess_result(directory, returncode=0, stdout="", stderr="")
            self.assertFalse(result["measurement_valid"])
            self.assertTrue(any("NDJSON ply sequence" in error for error in result["validation_errors"]))

    def test_missing_one_middle_move_is_invalid_even_when_another_move_remains(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(directory)
            event_path = directory / "events.ndjson"
            events = [json.loads(line) for line in event_path.read_text().splitlines()]
            events = [
                event for event in events
                if not (event["event"] == "move" and event.get("game") == 1 and event.get("ply") == 2)
            ]
            event_path.write_text("\n".join(json.dumps(event) for event in events) + "\n", encoding="utf-8")
            result = validate_fastchess_result(directory, returncode=0, stdout="", stderr="")
            self.assertFalse(result["measurement_valid"])
            self.assertTrue(any("finished plies=" in error or "ply sequence" in error for error in result["validation_errors"]))
            self.assertTrue(any("PGN move sequence does not match NDJSON" in error for error in result["validation_errors"]))

    def test_pgn_move_mismatch_is_invalid(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(directory)
            pgn_path = directory / "games.pgn"
            pgn = pgn_path.read_text(encoding="utf-8")
            pgn_path.write_text(pgn.replace("e8f8", "e8f7", 1), encoding="utf-8")
            result = validate_fastchess_result(directory, returncode=0, stdout="", stderr="")
            self.assertFalse(result["measurement_valid"])
            self.assertTrue(any("PGN move sequence does not match NDJSON" in error for error in result["validation_errors"]))

    def test_pgn_movetext_result_mismatch_is_invalid(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(directory)
            pgn_path = directory / "games.pgn"
            pgn = pgn_path.read_text(encoding="utf-8")
            pgn_path.write_text(pgn.replace("f8e8 1/2-1/2", "f8e8 1-0", 1), encoding="utf-8")
            result = validate_fastchess_result(directory, returncode=0, stdout="", stderr="")
            self.assertFalse(result["measurement_valid"])
            self.assertTrue(any("movetext result token" in error or "header/movetext result mismatch" in error
                                for error in result["validation_errors"]))

    def test_abnormal_tournament_finish_reason_is_invalid(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(directory)
            event_path = directory / "events.ndjson"
            events = [json.loads(line) for line in event_path.read_text().splitlines()]
            events[-1]["reason"] = "error"
            event_path.write_text("\n".join(json.dumps(event) for event in events) + "\n", encoding="utf-8")
            result = validate_fastchess_result(directory, returncode=0, stdout="", stderr="")
            self.assertFalse(result["measurement_valid"])
            self.assertTrue(any("did not finish normally or at an SPRT boundary" in error for error in result["validation_errors"]))

    def test_valid_pair_with_inconclusive_sprt_is_valid_but_not_strength_pass(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(directory)
            result = validate_fastchess_result(
                directory, returncode=0,
                stdout="LLR: 0.01 (+0.0%) (-2.94, 2.94) [0.00, 2.00]\n", stderr="",
            )
            self.assertTrue(result["measurement_valid"])
            self.assertEqual(result["sprt"]["decision"], "inconclusive")
            self.assertEqual(result["sprt"]["tournament_finish_reason"], "completed")

    def test_final_result_must_match_replayed_board_outcome(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(directory, result_override="1-0")
            result = validate_fastchess_result(
                directory, returncode=0,
                stdout="LLR: 0.01 (+0.0%) (-2.94, 2.94) [0.00, 2.00]\n", stderr="",
            )
            self.assertFalse(result["measurement_valid"])
            self.assertTrue(any(
                "conflicts with final board outcome" in error
                for error in result["validation_errors"]
            ))

    def test_draw_without_a_replayed_draw_condition_is_invalid(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(
                directory, start_fen=chess.STARTING_FEN,
                moves=("e2e4", "e7e5"), result_override="1/2-1/2",
                reason_override="Draw by 3-fold repetition",
            )
            result = validate_fastchess_result(
                directory, returncode=0,
                stdout="LLR: 0.01 (+0.0%) (-2.94, 2.94) [0.00, 2.00]\n", stderr="",
            )
            self.assertFalse(result["measurement_valid"])
            self.assertTrue(any(
                "not supported by the replayed final position" in error
                or "not supported by the replayed final position or recognized termination reason" in error
                for error in result["validation_errors"]
            ))

    def test_draw_reason_must_match_an_available_draw_condition(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(directory, reason_override="Draw by 50-move rule")
            result = validate_fastchess_result(
                directory, returncode=0,
                stdout="LLR: 0.01 (+0.0%) (-2.94, 2.94) [0.00, 2.00]\n", stderr="",
            )
            self.assertFalse(result["measurement_valid"])
            self.assertTrue(any(
                "termination reason" in error or "not supported by the replayed final position" in error for error in result["validation_errors"]
            ))

    def test_draw_reason_must_be_supported_by_fastchess_version(self):
        board = chess.Board("4k3/8/8/8/8/8/8/R3K3 w - - 150 76")
        self.assertIsNotNone(board.outcome(claim_draw=True))
        errors = validate_replayed_game_outcome(
            board,
            {"result": "1/2-1/2", "reason": "Draw by 75-move rule", "plies": 150},
            1,
        )
        self.assertTrue(any("termination reason" in error or "not supported by the replayed final position" in error for error in errors))

    def test_draw_reason_must_match_exact_fastchess_text(self):
        board = chess.Board("4k3/8/8/8/8/8/8/R3K3 w - - 0 1")
        for token in (
            "e1f1", "e8f8", "f1e1", "f8e8",
            "e1f1", "e8f8", "f1e1", "f8e8",
        ):
            board.push_uci(token)
        self.assertEqual(board.outcome(claim_draw=True).termination, chess.Termination.THREEFOLD_REPETITION)
        errors = validate_replayed_game_outcome(
            board,
            {
                "termination": "normal", "result": "1/2-1/2",
                "reason": "Result recorded: Draw by 3-fold repetition", "plies": 8,
            },
            1,
        )
        self.assertTrue(any("termination reason" in error or "not supported by the replayed final position" in error for error in errors))

    def test_draw_reason_case_must_match_fastchess_exactly(self):
        board = chess.Board("4k3/8/8/8/8/8/8/R3K3 w - - 0 1")
        for token in (
            "e1f1", "e8f8", "f1e1", "f8e8",
            "e1f1", "e8f8", "f1e1", "f8e8",
        ):
            board.push_uci(token)
        errors = validate_replayed_game_outcome(
            board,
            {
                "termination": "normal", "result": "1/2-1/2",
                "reason": "draw by 3-fold repetition", "plies": 8,
            },
            1,
        )
        self.assertTrue(any("termination reason" in error for error in errors))

    def test_draw_not_accepted_before_actual_threefold_repetition(self):
        board = chess.Board("4k3/8/8/8/8/8/8/R3K3 w - - 0 1")
        for token in (
            "e1f1", "e8f8", "f1e1", "f8e8",
            "e1f1", "e8f8", "f1e1",
        ):
            board.push_uci(token)
        self.assertTrue(board.can_claim_threefold_repetition())
        self.assertFalse(board.is_repetition(3))
        errors = validate_replayed_game_outcome(
            board,
            {"result": "1/2-1/2", "reason": "Draw by 3-fold repetition", "plies": 7},
            1,
        )
        self.assertTrue(any("termination reason" in error for error in errors))

    def test_draw_not_accepted_before_actual_fifty_move_threshold(self):
        board = chess.Board("4k3/8/8/8/8/8/8/R3K3 w - - 99 50")
        self.assertTrue(board.can_claim_fifty_moves())
        self.assertFalse(board.is_fifty_moves())
        errors = validate_replayed_game_outcome(
            board,
            {"result": "1/2-1/2", "reason": "Draw by fifty moves rule", "plies": 99},
            1,
        )
        self.assertTrue(any("not supported by the replayed final position" in error for error in errors))

    def test_actual_fifty_move_threshold_matches_fastchess_reason(self):
        board = chess.Board("4k3/8/8/8/8/8/8/R3K3 w - - 100 51")
        self.assertTrue(board.is_fifty_moves())
        errors = validate_replayed_game_outcome(
            board,
            {"result": "1/2-1/2", "reason": "Draw by fifty moves rule", "plies": 100},
            1,
        )
        self.assertEqual(errors, [])

    def test_checkmate_precedes_fifty_move_clock_draw(self):
        board = chess.Board("rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 100 3")
        self.assertTrue(board.is_checkmate())
        self.assertEqual(board.halfmove_clock, 100)
        errors = validate_replayed_game_outcome(
            board,
            {"result": "0-1", "reason": "Black mates", "plies": 4},
            1,
        )
        self.assertEqual(errors, [])

    def test_fastchess_insufficient_material_piece_count_branches(self):
        cases = (
            ("8/8/8/8/8/2B5/8/K6k w - - 0 1", True),   # K+B vs K
            ("8/8/8/8/8/8/4R3/K6k w - - 0 1", False),  # K+R vs K
            ("8/8/8/8/8/2B1B3/8/K6k w - - 0 1", True),  # K+2 same-color bishops vs K
            ("8/8/8/8/8/2BB4/8/K6k w - - 0 1", False), # K+2 opposite-color bishops vs K
            ("8/8/8/8/8/2Bb4/8/K6k w - - 0 1", False), # opposite-color bishops, one each
            ("8/8/8/8/8/2B1b3/8/K6k w - - 0 1", True),  # same-color bishops, one each
        )
        for fen, expected in cases:
            with self.subTest(fen=fen):
                board = chess.Board(fen)
                self.assertTrue(board.is_valid(), fen)
                self.assertEqual(is_fastchess_insufficient_material(board), expected)

    def test_three_same_color_bishops_follow_fastchess_material_limit(self):
        # python-chess considers this dead material, but Fastchess v1.8.3-alpha
        # deliberately only adjudicates its four-piece bishop cases.
        board = chess.Board("8/8/8/2b5/8/2B1B3/8/K6k w - - 0 1")
        self.assertTrue(board.is_valid())
        self.assertTrue(board.is_insufficient_material())
        self.assertFalse(is_fastchess_insufficient_material(board))

        maxmoves_finished = {
            "termination": "adjudication", "result": "1/2-1/2",
            "reason": "Draw by adjudication", "plies": MAX_MOVES * 2,
        }
        self.assertEqual(validate_replayed_game_outcome(board, maxmoves_finished, 1), [])

        false_material_result = {
            "termination": "normal", "result": "1/2-1/2",
            "reason": "Draw by insufficient mating material", "plies": 0,
        }
        errors = validate_replayed_game_outcome(board, false_material_result, 1)
        self.assertTrue(any(
            "not supported by the replayed final position" in error
            for error in errors
        ))

    def test_fastchess_four_piece_same_color_bishop_draw(self):
        board = chess.Board("8/8/8/2b5/8/2B5/8/K6k w - - 0 1")
        self.assertTrue(board.is_valid())
        self.assertTrue(is_fastchess_insufficient_material(board))
        errors = validate_replayed_game_outcome(
            board,
            {
                "termination": "normal", "result": "1/2-1/2",
                "reason": "Draw by insufficient mating material", "plies": 0,
            },
            1,
        )
        self.assertEqual(errors, [])

    def test_fastchess_insufficient_mating_material_reason_is_valid(self):
        board = chess.Board("k7/8/8/8/8/8/8/4K3 w - - 0 1")
        errors = validate_replayed_game_outcome(
            board,
            {"result": "1/2-1/2", "reason": "Draw by insufficient mating material", "plies": 0},
            1,
        )
        self.assertEqual(errors, [])

    def test_fastchess_maxmoves_adjudication_requires_400_plies(self):
        board = chess.Board(chess.STARTING_FEN)
        valid_finished = {
            "termination": "adjudication", "result": "1/2-1/2",
            "reason": "Draw by adjudication", "plies": MAX_MOVES * 2,
        }
        short_finished = {**valid_finished, "plies": MAX_MOVES * 2 - 1}
        long_finished = {**valid_finished, "plies": MAX_MOVES * 2 + 1}
        wrong_termination = {**valid_finished, "termination": "normal"}
        wrong_reason = {**valid_finished, "reason": "Draw by 3-fold repetition"}
        wrong_case = {**valid_finished, "reason": "draw by adjudication"}
        self.assertTrue(is_valid_maxmoves_adjudication(valid_finished))
        self.assertFalse(is_valid_maxmoves_adjudication(short_finished))
        self.assertFalse(is_valid_maxmoves_adjudication(long_finished))
        self.assertFalse(is_valid_maxmoves_adjudication(wrong_termination))
        self.assertFalse(is_valid_maxmoves_adjudication(wrong_reason))
        self.assertFalse(is_valid_maxmoves_adjudication(wrong_case))
        valid = validate_replayed_game_outcome(board, valid_finished, 1)
        invalid = validate_replayed_game_outcome(board, short_finished, 1)
        self.assertEqual(valid, [])
        self.assertTrue(invalid)

    def test_maxmoves_adjudication_cannot_override_an_existing_chess_draw(self):
        # This position already satisfies threefold repetition, so Fastchess
        # must finish as a normal chess-rule draw before reaching -maxmoves.
        board = chess.Board("4k3/8/8/8/8/8/8/R3K3 w - - 0 1")
        moves = ("e1f1", "e8f8", "f1e1", "f8e8",
                 "e1f1", "e8f8", "f1e1", "f8e8")
        for token in moves:
            board.push_uci(token)
        self.assertEqual(board.outcome(claim_draw=True).termination, chess.Termination.THREEFOLD_REPETITION)
        errors = validate_replayed_game_outcome(
            board,
            {
                "termination": "adjudication", "result": "1/2-1/2",
                "reason": "Draw by adjudication", "plies": MAX_MOVES * 2,
            },
            1,
        )
        self.assertTrue(any("termination reason" in error for error in errors))

    def test_replayed_checkmate_with_matching_result_is_valid(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(
                directory, start_fen=chess.STARTING_FEN,
                moves=("f2f3", "e7e5", "g2g4", "d8h4"),
            )
            result = validate_fastchess_result(
                directory, returncode=0,
                stdout="LLR: 0.01 (+0.0%) (-2.94, 2.94) [0.00, 2.00]\n", stderr="",
            )
            self.assertTrue(result["measurement_valid"], result["validation_errors"])
            self.assertEqual(set(result["game_results"].values()), {"0-1"})

    def test_fastchess_fen_uses_legal_en_passant_field_after_double_push(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(
                directory, start_fen=chess.STARTING_FEN,
                moves=("e2e4", "e7e5", "g1f3", "b8c6", "f3g1", "c6b8",
                       "g1f3", "b8c6", "f3g1", "c6b8"),
            )
            event_path = directory / "events.ndjson"
            events = [json.loads(line) for line in event_path.read_text(encoding="utf-8").splitlines()]
            first_white_move = next(
                event for event in events
                if event.get("event") == "move" and event.get("game") == 1 and event.get("ply") == 1
            )
            # e2e4 creates the formal FEN target e3, but no black pawn can capture en-passant.
            # Fastchess records the legally capturable target form, so the field is '-'.
            self.assertEqual(first_white_move["move"], "e2e4")
            self.assertEqual(first_white_move["fen"].split()[3], "-")
            result = validate_fastchess_result(
                directory, returncode=0,
                stdout="LLR: 0.01 (+0.0%) (-2.94, 2.94) [0.00, 2.00]\n", stderr="",
            )
            self.assertTrue(result["measurement_valid"], result["validation_errors"])

    def test_missing_sprt_summary_is_not_strength_decision(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(directory)
            result = validate_fastchess_result(directory, returncode=0, stdout="Finished match\n", stderr="")
            self.assertTrue(result["measurement_valid"])
            self.assertEqual(result["sprt"]["decision"], "unavailable")

    def test_incomplete_tournament_without_sprt_boundary_is_invalid(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(directory, rounds=1)
            path = directory / "events.ndjson"
            events = [json.loads(line) for line in path.read_text().splitlines()]
            events[0]["total_games"] = 8
            path.write_text("\n".join(json.dumps(event) for event in events) + "\n", encoding="utf-8")
            result = validate_fastchess_result(
                directory, returncode=0,
                stdout="LLR: 0.01 (+0.0%) (-2.94, 2.94) [0.00, 2.00]\n", stderr="",
            )
            self.assertFalse(result["measurement_valid"])

    def test_early_sprt_boundary_allows_complete_pair_before_scheduled_limit(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(directory, rounds=1, finish_reason="sprt_h1")
            path = directory / "events.ndjson"
            events = [json.loads(line) for line in path.read_text().splitlines()]
            events[0]["total_games"] = 100
            path.write_text("\n".join(json.dumps(event) for event in events) + "\n", encoding="utf-8")
            result = validate_fastchess_result(
                directory, returncode=0,
                stdout="LLR: 3.00 (+3.2%) (-2.94, 2.94) [0.00, 2.00]\n", stderr="",
            )
            self.assertTrue(result["measurement_valid"])
            self.assertEqual(result["sprt"]["decision"], "h1_accepted")

    def test_sprt_finish_reason_must_match_last_llr_decision(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(directory, rounds=1, finish_reason="sprt_h1")
            path = directory / "events.ndjson"
            events = [json.loads(line) for line in path.read_text().splitlines()]
            events[0]["total_games"] = 100
            path.write_text("\n".join(json.dumps(event) for event in events) + "\n", encoding="utf-8")
            result = validate_fastchess_result(
                directory, returncode=0,
                stdout="LLR: -3.00 (-3.2%) (-2.94, 2.94) [0.00, 2.00]\n", stderr="",
            )
            self.assertFalse(result["measurement_valid"])
            self.assertTrue(any(
                "conflicts with last SPRT summary" in error for error in result["validation_errors"]
            ))

    def test_nonzero_exit_is_invalid_even_when_events_are_complete(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(directory)
            result = validate_fastchess_result(directory, returncode=1, stdout="", stderr="")
            self.assertFalse(result["measurement_valid"])

if __name__ == "__main__":
    unittest.main()
