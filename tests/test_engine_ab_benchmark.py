import json
import subprocess
from pathlib import Path
import sys
import tempfile
import unittest

import chess

from tools.benchmark_engine_ab import (
    DEFAULT_BASELINE_SHA,
    DEFAULT_OPENING_SEED,
    DECISION_FILES,
    OPENINGS,
    OPENING_VARIANTS_PER_FAMILY,
    MAX_MOVES,
    add_verified_worktree,
    apply_shared_protocol_overlay,
    git_blob_sha,
    build_fastchess_command,
    build_opening_epd,
    remove_engine_worktrees,
    validate_harness_checkout,
    summarize_opening_strata,
    summarize_paired_results,
    is_valid_maxmoves_adjudication,
    parse_sprt_summary,
    all_wins_sprt_llr,
    all_losses_sprt_llr,
    minimum_rounds_for_h1,
    minimum_rounds_for_h0,
    summarize_strength_status,
    is_fastchess_insufficient_material,
    validate_replayed_game_outcome,
    validate_fastchess_result,
    validate_sha,
    run_experiment,
)


class TestEngineABBenchmark(unittest.TestCase):
    def test_full_sha_validation_rejects_short_and_non_hex_values(self):
        self.assertEqual(validate_sha("a" * 40), "a" * 40)
        for value in ("a" * 39, "A" * 40, "g" * 40, "main"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    validate_sha(value)

    def test_shared_protocol_overlay_replaces_both_identical_pinned_protocols(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            baseline = root / "baseline"
            candidate = root / "candidate"
            overlay = root / "overlay-uci.py"
            for worktree in (baseline, candidate):
                (worktree / "pychess_engine").mkdir(parents=True)
                (worktree / "pychess_engine" / "uci.py").write_bytes(b"original shared UCI")
            overlay.write_bytes(b"repaired shared UCI")

            original_blob = git_blob_sha(b"original shared UCI")
            result = apply_shared_protocol_overlay(
                baseline,
                candidate,
                overlay,
                baseline_uci_blob_sha=original_blob,
                candidate_uci_blob_sha=original_blob,
            )

            baseline_bytes = (baseline / "pychess_engine" / "uci.py").read_bytes()
            candidate_bytes = (candidate / "pychess_engine" / "uci.py").read_bytes()
            self.assertEqual(baseline_bytes, b"repaired shared UCI")
            self.assertEqual(candidate_bytes, baseline_bytes)
            self.assertTrue(result["original_blobs_identical"])
            self.assertTrue(result["applied_to_both"])
            self.assertEqual(result["overlay_blob_sha"], git_blob_sha(b"repaired shared UCI"))

    def test_shared_protocol_overlay_refuses_different_pinned_protocols(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            baseline = root / "baseline"
            candidate = root / "candidate"
            overlay = root / "overlay-uci.py"
            for worktree in (baseline, candidate):
                (worktree / "pychess_engine").mkdir(parents=True)
                (worktree / "pychess_engine" / "uci.py").write_bytes(b"shared UCI")
            overlay.write_bytes(b"new UCI")

            with self.assertRaisesRegex(ValueError, "pinned baseline and candidate UCI blobs differ"):
                apply_shared_protocol_overlay(
                    baseline,
                    candidate,
                    overlay,
                    baseline_uci_blob_sha=git_blob_sha(b"shared UCI"),
                    candidate_uci_blob_sha=git_blob_sha(b"different UCI"),
                )

    def test_baseline_defaults_to_integrated_pr23_head(self):
        self.assertEqual(DEFAULT_BASELINE_SHA, "42e99cab2a90f3207ee4165577f9624491db5a9a")

    def test_harness_checkout_is_pinned_separately_from_engine_candidate(self):
        sha = "a" * 40
        self.assertEqual(validate_harness_checkout(sha, sha), sha)
        with self.assertRaisesRegex(ValueError, "Benchmark harness checkout mismatch"):
            validate_harness_checkout("a" * 40, "b" * 40)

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

    def test_openings_are_640_unique_legal_and_deterministic(self):
        lines, metadata = build_opening_epd(DEFAULT_OPENING_SEED)
        again, again_metadata = build_opening_epd(DEFAULT_OPENING_SEED)
        expected = len(OPENINGS) * OPENING_VARIANTS_PER_FAMILY
        self.assertEqual(expected, 640)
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
        self.assertEqual(len(first), 640)
        self.assertEqual(len(second), 640)
        self.assertNotEqual(first, second)

    def test_fixed_nodes_command_puts_candidate_first_and_uses_strict_seeded_protocol(self):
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
        self.assertIn("-strict", command)
        self.assertIn("-maxmoves", command)
        self.assertEqual(command[command.index("-maxmoves") + 1], str(MAX_MOVES))
        self.assertIn("order=random", command)
        self.assertEqual(command[command.index("-srand") + 1], "1234")
        self.assertIn("-report", command)
        self.assertEqual(command[command.index("-report") + 1], "penta=true")
        self.assertIn("-sprt", command)
        self.assertNotIn("tc=10+0.1", command)

    def test_fastchess_command_enables_engine_and_search_telemetry(self):
        command = build_fastchess_command(
            Path("/tmp/fastchess"), sys.executable,
            Path("/tmp/baseline"), Path("/tmp/candidate"),
            Path("/tmp/openings.epd"), Path("/tmp/out"),
            mode="fixed_nodes", rounds=2, nodes_per_move=100_000,
            time_control="10+1", hash_mb=32, elo0=0.0, elo1=2.0,
            alpha=0.05, beta=0.05,
        )
        self.assertIn("hashfull=true", command)
        self.assertIn("latency=true", command)
        self.assertIn("-show-latency", command)
        self.assertIn("engine=true", command)
        self.assertIn("nodes=true", command)
        self.assertIn("nps=true", command)
        self.assertIn("pv=true", command)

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
        self.assertIn("-strict", command)
        self.assertEqual(command[command.index("-report") + 1], "penta=true")

    def test_default_pentanomial_h0_and_h1_reachability_floors(self):
        self.assertEqual(minimum_rounds_for_h0(), 511)
        self.assertEqual(minimum_rounds_for_h1(), 513)
        lower = __import__("math").log(0.05 / 0.95)
        upper = __import__("math").log(0.95 / 0.05)
        self.assertAlmostEqual(all_losses_sprt_llr(510), -2.9442574141, places=8)
        self.assertAlmostEqual(all_losses_sprt_llr(511), -2.9500304452, places=8)
        self.assertAlmostEqual(all_wins_sprt_llr(512), 2.9388373633, places=8)
        self.assertAlmostEqual(all_wins_sprt_llr(513), 2.9445772577, places=8)
        self.assertGreater(all_losses_sprt_llr(510), lower)
        self.assertLessEqual(all_losses_sprt_llr(511), lower)
        self.assertLess(all_wins_sprt_llr(512), upper)
        self.assertGreaterEqual(all_wins_sprt_llr(513), upper)

    def test_sprt_parser_distinguishes_hypothesis_boundaries(self):
        self.assertEqual(parse_sprt_summary("LLR: 3.00 (+3.2%) (-2.94, 2.94) [0.00, 2.00]")["decision"], "h1_accepted")
        self.assertEqual(parse_sprt_summary("LLR: -3.00 (-3.2%) (-2.94, 2.94) [0.00, 2.00]")["decision"], "h0_accepted")
        self.assertEqual(parse_sprt_summary("LLR: 0.01 (+0.0%) (-2.94, 2.94) [0.00, 2.00]")["decision"], "inconclusive")
        self.assertEqual(parse_sprt_summary("no summary")["decision"], "unavailable")
        self.assertEqual(parse_sprt_summary("LLR: nan (x) (-2.94, 2.94)")["decision"], "inconclusive")

    def test_invalid_measurement_suppresses_any_sprt_strength_claim(self):
        experiments = {
            "fixed_nodes": {"sprt": {"decision": "h1_accepted"}, "rounds_completed": 100},
            "fixed_time": {"sprt": {"decision": "h1_accepted"}, "rounds_completed": 100},
        }
        self.assertEqual(
            summarize_strength_status(experiments, measurement_valid=False, smoke_test=False, decision_logic_changed=True, rounds=100),
            "not_evaluable_invalid_measurement",
        )

    def test_strength_summary_requires_valid_both_modes(self):
        experiments = {
            "fixed_nodes": {"sprt": {"decision": "h1_accepted"}, "rounds_completed": 600},
            "fixed_time": {"sprt": {"decision": "h1_accepted"}, "rounds_completed": 600},
        }
        self.assertEqual(
            summarize_strength_status(experiments, measurement_valid=True, smoke_test=False, decision_logic_changed=True, rounds=640),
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
            "fixed_nodes": {"sprt": {"decision": "h1_accepted"}, "rounds_completed": 100},
            "fixed_time": {"sprt": {"decision": "h1_accepted"}, "rounds_completed": 100},
        }
        self.assertEqual(
            summarize_strength_status(experiments, measurement_valid=True, smoke_test=True, decision_logic_changed=True, rounds=2),
            "not_evaluable_smoke_or_no_engine_change",
        )

    def test_no_decision_logic_change_cannot_issue_strength_conclusion(self):
        experiments = {
            "fixed_nodes": {"sprt": {"decision": "h1_accepted"}, "rounds_completed": 100},
            "fixed_time": {"sprt": {"decision": "h1_accepted"}, "rounds_completed": 100},
        }
        self.assertEqual(
            summarize_strength_status(experiments, measurement_valid=True, smoke_test=False, decision_logic_changed=False, rounds=100),
            "not_evaluable_smoke_or_no_engine_change",
        )

    def test_small_manual_run_cannot_issue_strength_conclusion(self):
        experiments = {
            "fixed_nodes": {"sprt": {"decision": "h1_accepted"}, "rounds_completed": 2},
            "fixed_time": {"sprt": {"decision": "h1_accepted"}, "rounds_completed": 2},
        }
        self.assertEqual(
            summarize_strength_status(experiments, measurement_valid=True, smoke_test=False, decision_logic_changed=True, rounds=2),
            "not_evaluable_below_sprt_reachability_floor",
        )

    def test_early_h1_boundary_below_pentanomial_floor_cannot_issue_strength_verdict(self):
        experiments = {
            "fixed_nodes": {"sprt": {"decision": "h1_accepted"}, "rounds_completed": 512},
            "fixed_time": {"sprt": {"decision": "h1_accepted"}, "rounds_completed": 600},
        }
        self.assertEqual(
            summarize_strength_status(experiments, measurement_valid=True, smoke_test=False, decision_logic_changed=True, rounds=640),
            "not_evaluable_below_sprt_reachability_floor",
        )

    def test_missing_completed_round_count_cannot_issue_strength_verdict(self):
        experiments = {
            "fixed_nodes": {"sprt": {"decision": "h1_accepted"}},
            "fixed_time": {"sprt": {"decision": "h1_accepted"}, "rounds_completed": 100},
        }
        self.assertEqual(
            summarize_strength_status(experiments, measurement_valid=True, smoke_test=False, decision_logic_changed=True, rounds=640),
            "not_evaluable_below_sprt_reachability_floor",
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
            (directory / "fastchess.log").write_text("[WARN ] No info line available\n", encoding="utf-8")



    def test_all_pentanomial_bins_follow_candidate_engine_perspective(self):
        outcomes = [
            ("W", "W", "WW"),
            ("W", "D", "WD"),
            ("W", "L", "WL_DD"),
            ("D", "D", "WL_DD"),
            ("L", "D", "LD"),
            ("L", "L", "LL"),
        ]
        completed = {}
        starts = {}
        finishes = {}
        white_result = {"W": "1-0", "D": "1/2-1/2", "L": "0-1"}
        black_result = {"W": "0-1", "D": "1/2-1/2", "L": "1-0"}
        for round_number, (candidate_white, candidate_black, _) in enumerate(outcomes, start=1):
            first_id, second_id = round_number * 2 - 1, round_number * 2
            first = {
                "game": first_id, "round": round_number,
                "white": "PyChess-candidate", "black": "PyChess-baseline",
                "start_fen": "4k3/8/8/8/8/8/8/R3K3 w - - 0 1",
            }
            second = {
                "game": second_id, "round": round_number,
                "white": "PyChess-baseline", "black": "PyChess-candidate",
                "start_fen": first["start_fen"],
            }
            starts[first_id], starts[second_id] = first, second
            finishes[first_id] = {"result": white_result[candidate_white]}
            finishes[second_id] = {"result": black_result[candidate_black]}
            completed[round_number] = [first, second]
        summary = summarize_paired_results(completed, starts, finishes)
        self.assertEqual(
            summary["pentanomial_counts"],
            {"LL": 1, "LD": 1, "WL_DD": 2, "WD": 1, "WW": 1},
        )
        self.assertEqual(summary["candidate_game_wdl"], {"wins": 4, "draws": 4, "losses": 4})
        self.assertEqual(summary["candidate_color_wdl"]["white"], {"wins": 3, "draws": 1, "losses": 2})
        self.assertEqual(summary["candidate_color_wdl"]["black"], {"wins": 1, "draws": 3, "losses": 2})

    def test_candidate_color_wdl_and_pentanomial_bins_are_reported(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(directory, rounds=2)
            result = validate_fastchess_result(
                directory, returncode=0,
                stdout="LLR: 0.01 (+0.0%) (-2.94, 2.94) [0.00, 2.00]\n", stderr="",
            )
            self.assertEqual(result["candidate_game_wdl"], {"wins": 0, "draws": 4, "losses": 0})
            self.assertEqual(result["candidate_draw_rate"], 1.0)
            self.assertEqual(result["candidate_color_wdl"]["white"]["draws"], 2)
            self.assertEqual(result["candidate_color_wdl"]["black"]["draws"], 2)
            self.assertEqual(result["pentanomial_counts"]["WL_DD"], 2)
            self.assertEqual(sum(result["pentanomial_counts"].values()), 2)
            self.assertEqual(len(result["pair_results"]), 2)

    def test_opening_stratification_reports_family_and_order_quartiles(self):
        pair_results = [
            {"round": i, "start_fen": "4k3/8/8/8/8/8/8/R3K3 w - - 0 1",
             "candidate_pair_score": 0.5, "pentanomial_bin": "WL_DD"}
            for i in range(1, 5)
        ]
        metadata = [{
            "fastchess_start_fen": "4k3/8/8/8/8/8/8/R3K3 w - - 17 42",
            "opening_family": "test-family",
        }]
        result = summarize_opening_strata(pair_results, metadata)
        self.assertEqual(result["by_opening_family"]["test-family"]["pairs"], 4)
        self.assertEqual(result["by_randomized_order_quartile"]["Q1"]["pairs"], 1)
        self.assertEqual(result["by_randomized_order_quartile"]["Q4"]["pairs"], 1)
        self.assertEqual(result["unmatched_pair_count"], 0)

    def test_rounds_completed_counts_only_pairs_with_both_finished_games(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(directory, rounds=2)
            event_path = directory / "events.ndjson"
            events = [json.loads(line) for line in event_path.read_text().splitlines()]
            events = [
                event for event in events
                if not (event.get("event") == "game_finished" and event.get("game") == 4)
            ]
            event_path.write_text(
                "\n".join(json.dumps(event) for event in events) + "\n", encoding="utf-8"
            )
            result = validate_fastchess_result(
                directory, returncode=0,
                stdout="LLR: 0.01 (+0.0%) (-2.94, 2.94) [0.00, 2.00]\n", stderr="",
            )
            self.assertFalse(result["measurement_valid"])
            self.assertEqual(result["games_started"], 4)
            self.assertEqual(result["games_finished"], 3)
            self.assertEqual(result["rounds_completed"], 1)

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

    def test_zero_exit_with_warning_is_invalid(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(directory, warning=True)
            result = validate_fastchess_result(
                directory, returncode=0,
                stdout="LLR: 0.01 (+0.0%) (-2.94, 2.94) [0.00, 2.00]\n", stderr="",
            )
            self.assertFalse(result["measurement_valid"])
            self.assertGreater(result["warning_count"], 0)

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

    def test_early_h1_boundary_below_pentanomial_floor_is_invalid(self):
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
                minimum_h1_rounds=513, minimum_h0_rounds=511,
            )
            self.assertFalse(result["measurement_valid"])
            self.assertEqual(result["sprt"]["decision"], "h1_accepted")
            self.assertTrue(any(
                "below the pentanomial H1 reachability floor of 513" in error
                for error in result["validation_errors"]
            ))

    def test_h0_boundary_below_pentanomial_h0_floor_is_invalid(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self._write_valid_tournament(directory, rounds=1, finish_reason="sprt_h0")
            path = directory / "events.ndjson"
            events = [json.loads(line) for line in path.read_text().splitlines()]
            events[0]["total_games"] = 100
            path.write_text("\n".join(json.dumps(event) for event in events) + "\n", encoding="utf-8")
            result = validate_fastchess_result(
                directory, returncode=0,
                stdout="LLR: -3.00 (-3.2%) (-2.94, 2.94) [0.00, 2.00]\n", stderr="",
                minimum_h1_rounds=513, minimum_h0_rounds=511,
            )
            self.assertFalse(result["measurement_valid"])
            self.assertEqual(result["sprt"]["decision"], "h0_accepted")
            self.assertTrue(any(
                "below the pentanomial H0 reachability floor of 511" in error
                for error in result["validation_errors"]
            ))

    def test_h0_decisions_can_be_evaluated_from_511_pairs_before_h1_floor(self):
        experiments = {
            "fixed_nodes": {"sprt": {"decision": "h0_accepted"}, "rounds_completed": 511},
            "fixed_time": {"sprt": {"decision": "h0_accepted"}, "rounds_completed": 512},
        }
        self.assertEqual(
            summarize_strength_status(
                experiments, measurement_valid=True, smoke_test=False,
                decision_logic_changed=True, rounds=640,
                minimum_h1_rounds=513, minimum_h0_rounds=511,
            ),
            "h0_accepted_in_both_modes",
        )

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



class TestRunExperimentEvidenceProtection(unittest.TestCase):
    def test_existing_evidence_is_never_deleted_or_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            output_dir = Path(temporary)
            evidence = {
                "games.pgn": b"prior-pgn",
                "events.ndjson": b"prior-events",
                "fastchess.log": b"prior-log",
                "stdout.txt": b"prior-stdout",
                "stderr.txt": b"prior-stderr",
            }
            for name, payload in evidence.items():
                (output_dir / name).write_bytes(payload)
            from unittest.mock import patch
            with patch("tools.benchmark_engine_ab.subprocess.Popen") as popen:
                with self.assertRaises(FileExistsError):
                    run_experiment(["unused-fastchess"], output_dir, 1, operation_id=f"unit-test:existing-evidence:{output_dir.resolve()}")
                popen.assert_not_called()
            for name, payload in evidence.items():
                self.assertEqual((output_dir / name).read_bytes(), payload, name)

    def test_stdout_and_stderr_are_streamed_to_durable_files(self):
        from unittest.mock import patch

        class FakeProcess:
            def __init__(self, stdout, stderr):
                self.returncode = None
                stdout.write("fastchess stdout\\n")
                stderr.write("fastchess stderr\\n")

            def poll(self):
                return self.returncode

            def wait(self, timeout=None):
                self.returncode = 0
                return self.returncode

        with tempfile.TemporaryDirectory() as temporary:
            output_dir = Path(temporary)
            with patch(
                "tools.benchmark_engine_ab.subprocess.Popen",
                side_effect=lambda *args, **kwargs: FakeProcess(kwargs["stdout"], kwargs["stderr"]),
            ), patch(
                "tools.benchmark_engine_ab.validate_fastchess_result",
                return_value={"sprt": {}, "rounds_completed": 0},
            ):
                result = run_experiment(["fake-fastchess"], output_dir, 5, operation_id=f"unit-test:stdout-stderr:{output_dir.resolve()}")
            self.assertEqual(result["returncode"], 0)
            self.assertEqual((output_dir / "stdout.txt").read_text(), "fastchess stdout\\n")
            self.assertEqual((output_dir / "stderr.txt").read_text(), "fastchess stderr\\n")

