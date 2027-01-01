from __future__ import annotations

import io
import json
from argparse import Namespace
import subprocess
import sys
import shutil
from pathlib import Path
import tempfile
import unittest

import chess
import chess.engine
import chess.pgn

from tools.analyze_loss_regressions import (
    _analyze_one_game,
    _terminal_record,
    compare_scores,
    detect_collapse,
    iter_pgn_games,
    move_facts,
    score_to_record,
    _write_json_atomic,
    _claimable_draws,
    analyse_snapshot,
    _analysis_quality,
    ROOT,
)
from tools.classify_chess_regressions import classify_move, classify_report


class FakeEngine:
    """Small deterministic UCI-analysis stand-in; no child process is started."""

    def analyse(self, board, limit, multipv=1):
        result = []
        for move in list(board.legal_moves)[:multipv]:
            child = board.copy(stack=False)
            child.push(move)
            pv = [move]
            if not child.is_game_over(claim_draw=False):
                replies = list(child.legal_moves)
                if replies:
                    pv.append(replies[0])
            result.append({
                "score": chess.engine.PovScore(chess.engine.Cp(0), board.turn),
                "depth": limit.depth,
                "seldepth": limit.depth,
                "nodes": 100,
                "time": 0.01,
                "pv": pv,
            })
        return result if multipv > 1 else result[0]


class DriftingFakeEngine(FakeEngine):
    """Fake engine whose score changes materially when requested depth increases."""

    def analyse(self, board, limit, multipv=1):
        result = super().analyse(board, limit, multipv)
        infos = result if isinstance(result, list) else [result]
        score_cp = 0 if limit.depth <= 4 else 260
        for info in infos:
            info["score"] = chess.engine.PovScore(
                chess.engine.Cp(score_cp),
                board.turn,
            )
        return infos if multipv > 1 else infos[0]


def _args(**overrides):
    values = {
        "max_plies": 0,
        "focus_player": None,
        "depth": 4,
        "multipv": 2,
        "stability_depth_offset": 0,
        "max_score_drift_cp": 150,
        "thresholds": {"review": 100, "major": 200, "severe": 400},
        "collapse_window": 3,
        "collapse_min_events": 2,
        "collapse_cumulative_window": 4,
        "collapse_cumulative_min_events": 2,
        "collapse_cumulative_min_loss_cp": 20,
        "collapse_cumulative_total_cp": 120,
        "collapse_cumulative_min_net_drop_cp": 50,
    }
    values.update(overrides)
    return Namespace(**values)


def _parse_one(pgn_text):
    game = chess.pgn.read_game(io.StringIO(pgn_text))
    if game is None:
        raise AssertionError("test PGN did not parse")
    return game


def _collapse_move(
    ply,
    side,
    cp_loss,
    quality="not_checked",
    before_cp=100,
    after_cp=None,
    transition=None,
    mate_transition=None,
    before_kind="cp",
    after_kind="cp",
):
    if after_cp is None and before_kind == after_kind == "cp":
        after_cp = before_cp - cp_loss
    before_stability = "stable" if quality == "stable" else (
        "unstable" if quality == "unstable" else "not_checked"
    )
    return {
        "ply": ply,
        "side": side,
        "cp_loss": cp_loss if before_kind == after_kind == "cp" else None,
        "score_transition": transition,
        "mate_transition": mate_transition,
        "analysis_quality": {
            "status": quality,
            "depths_match": True,
            "before_stability": before_stability,
            "after_stability": before_stability,
        },
        "analysis_before": {
            "depth": 8,
            "terminal": False,
            "stability": {"status": before_stability},
        },
        "analysis_after": {
            "depth": 8,
            "terminal": False,
            "stability": {"status": before_stability},
        },
        "score_before": {"kind": before_kind, "value_cp": before_cp} if before_kind == "cp" else {"kind": before_kind, "value": 4},
        "score_after": {"kind": after_kind, "value_cp": after_cp} if after_kind == "cp" else {"kind": after_kind, "value": -2},
    }


class TestLossRegressionAnalysis(unittest.TestCase):
    def test_score_is_normalized_to_requested_player_perspective(self):
        source = chess.engine.PovScore(chess.engine.Cp(175), chess.WHITE)
        record = score_to_record(source, chess.BLACK)
        self.assertEqual(record, {
            "kind": "cp",
            "value_cp": -175,
            "perspective": chess.COLOR_NAMES[chess.BLACK],
        })

    def test_mate_score_remains_mate_and_is_not_cp(self):
        source = chess.engine.PovScore(chess.engine.Mate(4), chess.WHITE)
        record = score_to_record(source, chess.WHITE)
        self.assertEqual(record["kind"], "mate")
        self.assertEqual(record["value"], 4)
        self.assertNotIn("value_cp", record)

    def test_cp_loss_is_calculated_only_for_cp_pairs(self):
        before = {"kind": "cp", "value_cp": 130}
        after = {"kind": "cp", "value_cp": -100}
        comparison = compare_scores(before, after)
        self.assertEqual(comparison["cp_loss"], 230)
        self.assertEqual(comparison["score_delta_cp"], -230)
        self.assertEqual(comparison["score_transition"], "advantage_to_disadvantage")

    def test_mate_transition_has_no_centipawn_loss(self):
        comparison = compare_scores(
            {"kind": "mate", "value": 5},
            {"kind": "mate", "value": -2},
        )
        self.assertIsNone(comparison["cp_loss"])
        self.assertEqual(comparison["mate_transition"], "winning_mate_to_losing_mate")

    def test_terminal_mate_is_recorded_separately(self):
        board = chess.Board()
        for token in ("f2f3", "e7e5", "g2g4", "d8h4"):
            move = chess.Move.from_uci(token)
            self.assertTrue(board.is_legal(move))
            board.push(move)
        terminal = _terminal_record(board, chess.BLACK)
        self.assertEqual(terminal["score"]["kind"], "terminal")
        self.assertEqual(terminal["score"]["terminal_status"], "checkmate")
        self.assertEqual(terminal["score"]["winner"], "black")


    def test_fifty_move_draw_claim_is_recorded_without_making_game_terminal(self):
        board = chess.Board()
        board.halfmove_clock = 100
        self.assertIsNone(board.outcome(claim_draw=False))
        claims = _claimable_draws(board)
        self.assertIn("fifty_move_rule", claims)
        snapshot = analyse_snapshot(FakeEngine(), board, chess.WHITE, 4, 1)
        self.assertFalse(snapshot["terminal"])
        self.assertIn("fifty_move_rule", snapshot["claimable_draws"])

    def test_threefold_draw_claim_is_recorded(self):
        board = chess.Board()
        for token in ("g1f3", "g8f6", "f3g1", "f6g8") * 2:
            move = chess.Move.from_uci(token)
            self.assertTrue(board.is_legal(move))
            board.push(move)
        self.assertIn("threefold_repetition", _claimable_draws(board))
        snapshot = analyse_snapshot(FakeEngine(), board, board.turn, 4, 1)
        self.assertIn("threefold_repetition", snapshot["claimable_draws"])

    def test_en_passant_move_facts_identify_the_captured_pawn(self):
        board = chess.Board("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 2")
        move = chess.Move.from_uci("e5d6")
        facts = move_facts(board, move)
        self.assertTrue(facts["capture"])
        self.assertTrue(facts["en_passant"])
        self.assertEqual(facts["captured_piece_type"], "PAWN")

    def test_progressive_collapse_starts_at_first_qualifying_move(self):
        white = chess.COLOR_NAMES[chess.WHITE]
        black = chess.COLOR_NAMES[chess.BLACK]
        moves = [
            _collapse_move(1, white, 110),
            _collapse_move(2, black, 0),
            _collapse_move(3, white, 120),
            _collapse_move(4, black, 0),
        ]
        result = detect_collapse(moves, chess.WHITE, window=3, min_events=2)
        self.assertTrue(result["detected"])
        self.assertEqual(result["kind"], "progressive")
        self.assertEqual(result["first_deterioration_ply"], 1)
        self.assertEqual(result["evidence_plies"], [1, 3])


    def test_two_small_losses_can_accumulate_into_progressive_collapse(self):
        white = chess.COLOR_NAMES[chess.WHITE]
        moves = [
            _collapse_move(1, white, 60, before_cp=400, after_cp=340),
            _collapse_move(3, white, 70, before_cp=320, after_cp=250),
        ]
        result = detect_collapse(moves, chess.WHITE)
        self.assertTrue(result["detected"])
        self.assertEqual(result["kind"], "progressive")
        self.assertEqual(result["trigger"], "cumulative_subthreshold_losses")
        self.assertEqual(result["evidence_plies"], [1, 3])
        self.assertEqual(result["cp_loss_sum"], 130)
        self.assertEqual(result["net_position_drop_cp"], 150)

    def test_cumulative_subthreshold_losses_detect_progressive_collapse(self):
        white = chess.COLOR_NAMES[chess.WHITE]
        black = chess.COLOR_NAMES[chess.BLACK]
        moves = [
            _collapse_move(1, white, 35, before_cp=420, after_cp=385),
            _collapse_move(2, black, 0),
            _collapse_move(3, white, 40, before_cp=350, after_cp=310),
            _collapse_move(4, black, 0),
            _collapse_move(5, white, 50, before_cp=275, after_cp=225),
        ]
        result = detect_collapse(moves, chess.WHITE)
        self.assertTrue(result["detected"])
        self.assertEqual(result["kind"], "progressive")
        self.assertEqual(result["trigger"], "cumulative_subthreshold_losses")
        self.assertEqual(result["first_deterioration_ply"], 1)
        self.assertEqual(result["evidence_plies"], [1, 3, 5])
        self.assertEqual(result["cp_loss_sum"], 125)
        self.assertGreaterEqual(result["net_position_drop_cp"], 50)

    def test_advantage_to_draw_or_worse_is_detected(self):
        white = chess.COLOR_NAMES[chess.WHITE]
        measured = compare_scores(
            {"kind": "cp", "value_cp": 180},
            {"kind": "cp", "value_cp": 0},
        )
        self.assertEqual(measured["score_transition"], "advantage_to_draw_or_worse")
        move = _collapse_move(7, white, 180, before_cp=180, after_cp=0)
        move.update(measured)
        result = detect_collapse([move], chess.WHITE)
        self.assertTrue(result["detected"])
        self.assertEqual(result["kind"], "advantage_to_draw_or_worse")
        self.assertEqual(result["trigger"], "advantage_to_draw_or_worse")

    def test_advantage_to_loss_is_detected_as_distinct_transition(self):
        white = chess.COLOR_NAMES[chess.WHITE]
        measured = compare_scores(
            {"kind": "cp", "value_cp": 220},
            {"kind": "cp", "value_cp": -110},
        )
        self.assertEqual(measured["score_transition"], "advantage_to_disadvantage")
        move = _collapse_move(11, white, 330, before_cp=220, after_cp=-110)
        move.update(measured)
        result = detect_collapse([move], chess.WHITE)
        self.assertTrue(result["detected"])
        self.assertEqual(result["kind"], "advantage_to_loss")
        self.assertEqual(result["first_deterioration_ply"], 11)

    def test_one_error_followed_by_stability_is_not_progressive_collapse(self):
        white = chess.COLOR_NAMES[chess.WHITE]
        moves = [
            _collapse_move(1, white, 180, before_cp=250, after_cp=70),
            _collapse_move(3, white, 0, before_cp=170, after_cp=175),
            _collapse_move(5, white, 0, before_cp=175, after_cp=180),
            _collapse_move(7, white, 0, before_cp=180, after_cp=180),
        ]
        result = detect_collapse(moves, chess.WHITE)
        self.assertFalse(result["detected"])
        self.assertEqual(result["first_deterioration_ply"], None)

    def test_unstable_deeper_search_evaluations_are_excluded(self):
        white = chess.COLOR_NAMES[chess.WHITE]
        moves = [
            _collapse_move(1, white, 45, "unstable", 360, 315),
            _collapse_move(3, white, 45, "unstable", 300, 255),
            _collapse_move(5, white, 45, "unstable", 245, 200),
        ]
        result = detect_collapse(moves, chess.WHITE)
        self.assertFalse(result["detected"])


    def test_deeper_search_score_drift_is_marked_unstable(self):
        board = chess.Board()
        snapshot = analyse_snapshot(
            DriftingFakeEngine(),
            board,
            chess.WHITE,
            depth=4,
            multipv=1,
            stability_depth_offset=1,
            max_score_drift_cp=100,
        )
        self.assertEqual(snapshot["stability"]["status"], "unstable")
        self.assertEqual(snapshot["stability"]["score_drift_cp"], 260)

    def test_analysis_quality_prefers_unstable_over_score_kind_mismatch(self):
        before = {
            "depth": 8,
            "score": {"kind": "mate", "value": 4},
            "terminal": False,
            "stability": {"status": "unstable"},
        }
        after = {
            "depth": 8,
            "score": {"kind": "cp", "value_cp": 120},
            "terminal": False,
            "stability": {"status": "stable"},
        }
        quality = _analysis_quality(before, after)
        self.assertEqual(quality["status"], "unstable")
        self.assertFalse(quality["score_kinds_match"])

    def test_mate_transition_is_detected_without_converting_to_cp(self):
        white = chess.COLOR_NAMES[chess.WHITE]
        move = _collapse_move(
            13, white, None, before_cp=None, after_cp=None,
            mate_transition="winning_mate_to_losing_mate",
            before_kind="mate", after_kind="mate",
        )
        result = detect_collapse([move], chess.WHITE)
        self.assertTrue(result["detected"])
        self.assertEqual(result["kind"], "mate_transition")
        self.assertIsNone(result["cp_loss_sum"])

    def test_unstable_mate_transition_is_not_counted_as_collapse(self):
        white = chess.COLOR_NAMES[chess.WHITE]
        move = _collapse_move(
            17, white, None, before_cp=None, after_cp=40,
            mate_transition="winning_mate_no_longer_proven",
            before_kind="mate", after_kind="cp",
        )
        move["analysis_quality"]["status"] = "unstable"
        move["analysis_before"]["stability"]["status"] = "unstable"
        result = detect_collapse([move], chess.WHITE)
        self.assertFalse(result["detected"])

    def test_mate_to_cp_loss_of_forced_win_is_detected_separately(self):
        white = chess.COLOR_NAMES[chess.WHITE]
        move = _collapse_move(
            15, white, None, before_cp=None, after_cp=40,
            mate_transition="winning_mate_no_longer_proven",
            before_kind="mate", after_kind="cp",
        )
        move["analysis_quality"]["status"] = "incomparable"
        result = detect_collapse([move], chess.WHITE)
        self.assertTrue(result["detected"])
        self.assertEqual(result["kind"], "mate_transition")
        self.assertEqual(result["trigger"], "winning_mate_no_longer_proven")

    def test_confidence_increases_with_verified_quality_and_more_evidence(self):
        white = chess.COLOR_NAMES[chess.WHITE]
        unchecked = [
            _collapse_move(1, white, 35, "not_checked", 420, 385),
            _collapse_move(3, white, 40, "not_checked", 350, 310),
            _collapse_move(5, white, 50, "not_checked", 275, 225),
        ]
        stable = [
            _collapse_move(1, white, 35, "stable", 420, 385),
            _collapse_move(3, white, 40, "stable", 350, 310),
            _collapse_move(5, white, 50, "stable", 275, 225),
            _collapse_move(7, white, 55, "stable", 220, 165),
        ]
        low_quality = detect_collapse(unchecked, chess.WHITE)
        high_quality = detect_collapse(stable, chess.WHITE)
        self.assertTrue(low_quality["detected"])
        self.assertTrue(high_quality["detected"])
        self.assertGreater(high_quality["confidence_score"], low_quality["confidence_score"])
        self.assertEqual(high_quality["confidence"], "high")
        self.assertEqual(high_quality["confidence_factors"]["stable_analysis_count"], 4)

    def test_partial_stability_check_cannot_produce_high_confidence(self):
        white = chess.COLOR_NAMES[chess.WHITE]
        moves = [
            _collapse_move(1, white, 35, "stable", 420, 385),
            _collapse_move(3, white, 40, "stable", 350, 310),
            _collapse_move(5, white, 50, "stable", 275, 225),
            _collapse_move(7, white, 55, "stable", 220, 165),
        ]
        moves[0]["analysis_after"]["stability"]["status"] = "not_checked"
        moves[0]["analysis_quality"]["after_stability"] = "not_checked"
        result = detect_collapse(moves, chess.WHITE)
        self.assertTrue(result["detected"])
        self.assertNotEqual(result["confidence"], "high")
        self.assertEqual(result["confidence_factors"]["partial_stability_analysis_count"], 1)

    def test_single_severe_blunder_is_detected_without_two_event_streak(self):
        white = chess.COLOR_NAMES[chess.WHITE]
        result = detect_collapse(
            [_collapse_move(9, white, 450)],
            chess.WHITE,
        )
        self.assertTrue(result["detected"])
        self.assertEqual(result["kind"], "single_shock")
        self.assertEqual(result["first_deterioration_ply"], 9)

    def test_no_collapse_is_reported_without_evidence(self):
        white = chess.COLOR_NAMES[chess.WHITE]
        result = detect_collapse(
            [_collapse_move(1, white, 30)],
            chess.WHITE,
        )
        self.assertFalse(result["detected"])

    def test_incomparable_depth_losses_do_not_create_collapse(self):
        white = chess.COLOR_NAMES[chess.WHITE]
        move = _collapse_move(1, white, 500, quality="incomparable")
        move["analysis_quality"]["depths_match"] = False
        result = detect_collapse([move], chess.WHITE)
        self.assertFalse(result["detected"])

    def test_json_checkpoint_is_atomic_and_readable(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            _write_json_atomic({"status": "completed", "count": 2}, path)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["count"], 2)
            self.assertFalse(path.with_name(path.name + ".tmp").exists())

    def test_pgn_reader_reconstructs_multiple_games(self):
        text = (
            '[Event "one"]\n[White "PyChess"]\n[Black "Other"]\n[Result "*"]\n\n1. e4 e5 *\n\n'
            '[Event "two"]\n[White "PyChess"]\n[Black "Other"]\n[Result "*"]\n\n1. d4 d5 *\n'
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "games.pgn"
            path.write_text(text, encoding="utf-8")
            games = list(iter_pgn_games(path))
        self.assertEqual(len(games), 2)
        self.assertEqual(list(games[0][1].mainline_moves())[0].uci(), "e2e4")
        self.assertEqual(list(games[1][1].mainline_moves())[0].uci(), "d2d4")

    def test_pgn_game_with_invalid_san_is_not_silently_analyzed(self):
        game = _parse_one(
            '[Event "invalid"]\n[White "PyChess"]\n[Black "Other"]\n[Result "*"]\n\n'
            '1. e4 e5 2. e5 *\n'
        )
        self.assertTrue(game.errors)
        record = _analyze_one_game(FakeEngine(), game, 1, "bad.pgn", _args())
        self.assertEqual(record["status"], "invalid_pgn")
        self.assertEqual(record["moves"], [])

    def test_valid_pgn_is_replayed_and_both_fens_are_recorded(self):
        game = _parse_one(
            '[Event "tiny"]\n[GameId "test-1"]\n[White "PyChess"]\n'
            '[Black "Other"]\n[Result "*"]\n\n1. e4 e5 *\n'
        )
        record = _analyze_one_game(FakeEngine(), game, 1, "tiny.pgn", _args())
        self.assertEqual(record["status"], "completed")
        self.assertEqual(len(record["moves"]), 2)
        first = record["moves"][0]
        self.assertEqual(first["played_move_uci"], "e2e4")
        self.assertEqual(first["score_perspective"], chess.COLOR_NAMES[chess.WHITE])
        self.assertEqual(first["fen_before"], chess.Board().fen(en_passant="fen"))
        self.assertNotEqual(first["fen_before"], first["fen_after"])
        self.assertIn("best_lines_before", first)
        self.assertIn("nodes", first["analysis_before"])


    def test_reference_pgn_fixture_has_known_and_legal_results(self):
        fixture = ROOT / "tests" / "data" / "loss_regression_reference.pgn"
        games = list(iter_pgn_games(fixture))
        self.assertEqual(len(games), 3)
        expected = ["0-1", "1-0", "1/2-1/2"]
        observed = []
        for index, game in games:
            board = game.board()
            for move in game.mainline_moves():
                self.assertTrue(board.is_legal(move), f"illegal move in fixture game {index}: {move}")
                board.push(move)
            observed.append(game.headers["Result"])
            record = _analyze_one_game(FakeEngine(), game, index, fixture.name, _args())
            self.assertEqual(record["status"], "completed")
            self.assertEqual(record["result"], game.headers["Result"])
        self.assertEqual(observed, expected)
        fools_mate = games[0][1].end().board()
        scholars_mate = games[1][1].end().board()
        repetition = games[2][1].end().board()
        self.assertTrue(fools_mate.is_checkmate())
        self.assertEqual(fools_mate.outcome(claim_draw=False).winner, chess.BLACK)
        self.assertTrue(scholars_mate.is_checkmate())
        self.assertEqual(scholars_mate.outcome(claim_draw=False).winner, chess.WHITE)
        self.assertTrue(repetition.can_claim_threefold_repetition())

    @unittest.skipUnless(shutil.which("stockfish"), "Stockfish binary is not installed")
    def test_reference_positions_are_compared_with_stockfish_when_available(self):
        fixture = ROOT / "tests" / "data" / "loss_regression_reference.pgn"
        games = list(iter_pgn_games(fixture))
        board = games[1][1].board()
        for move in list(games[1][1].mainline_moves())[:4]:
            board.push(move)
        positions = [chess.Board(), board]

        py_command = [sys.executable, str(ROOT / "engine.py")]
        stockfish_command = [shutil.which("stockfish")]
        comparisons = []
        with chess.engine.SimpleEngine.popen_uci(py_command, timeout=20) as py_engine:
            with chess.engine.SimpleEngine.popen_uci(stockfish_command, timeout=20) as sf_engine:
                for engine in (py_engine, sf_engine):
                    options = getattr(engine, "options", {})
                    requested = {k: v for k, v in {"Threads": 1, "Hash": 16}.items() if k in options}
                    if requested:
                        engine.configure(requested)
                for position in positions:
                    py_eval = analyse_snapshot(py_engine, position, chess.WHITE, 4, 1)
                    sf_eval = analyse_snapshot(sf_engine, position, chess.WHITE, 4, 1)
                    self.assertIn(py_eval["score"]["kind"], {"cp", "mate"})
                    self.assertIn(sf_eval["score"]["kind"], {"cp", "mate"})
                    delta_cp = None
                    if py_eval["score"]["kind"] == sf_eval["score"]["kind"] == "cp":
                        delta_cp = py_eval["score"]["value_cp"] - sf_eval["score"]["value_cp"]
                    comparisons.append({
                        "fen": position.fen(en_passant="fen"),
                        "pychess": py_eval["score"],
                        "stockfish": sf_eval["score"],
                        "delta_cp": delta_cp,
                    })
        self.assertEqual(len(comparisons), 2)
        # Expose measured, small-sample score deltas in CI logs when Stockfish exists.
        print("bounded PyChess/Stockfish evaluation cross-check:", json.dumps(comparisons, sort_keys=True))
        # This is an evaluation cross-check, not an assertion that two different
        # engines must agree or a claim about playing strength.
        self.assertTrue(all(item["pychess"] and item["stockfish"] for item in comparisons))

    def test_reference_pgn_fixture_runs_through_real_pychess_uci(self):
        fixture = ROOT / "tests" / "data" / "loss_regression_reference.pgn"
        with tempfile.TemporaryDirectory() as directory:
            output_path = Path(directory) / "reference.json"
            result = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "tools" / "analyze_loss_regressions.py"),
                    "--pgn", str(fixture),
                    "--output", str(output_path),
                    "--depth", "2",
                    "--multipv", "1",
                    "--threads", "1",
                    "--hash-mb", "16",
                    "--max-games", "0",
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=90,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            report = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "completed")
            self.assertEqual(report["summary"]["games_analyzed"], 3)
            self.assertEqual(report["summary"]["plies_analyzed"], 19)
            self.assertEqual([game["result"] for game in report["games"]], ["0-1", "1-0", "1/2-1/2"])
            self.assertEqual(
                [game["status"] for game in report["games"]],
                ["completed", "completed", "completed"],
            )

    def test_direct_cli_invocation_uses_real_pychess_uci_on_small_pgn(self):
        pgn = (
            '[Event "uci-smoke"]\n[GameId "uci-smoke-1"]\n'
            '[White "PyChess"]\n[Black "Other"]\n[Result "*"]\n\n'
            '1. e4 e5 *\n'
        )
        with tempfile.TemporaryDirectory() as directory:
            pgn_path = Path(directory) / "smoke.pgn"
            output_path = Path(directory) / "smoke.json"
            pgn_path.write_text(pgn, encoding="utf-8")
            result = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "tools" / "analyze_loss_regressions.py"),
                    "--pgn", str(pgn_path),
                    "--output", str(output_path),
                    "--depth", "2",
                    "--multipv", "1",
                    "--threads", "1",
                    "--hash-mb", "16",
                    "--max-games", "0",
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            report = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "completed")
            self.assertEqual(report["summary"]["games_analyzed"], 1)
            self.assertEqual(report["summary"]["plies_analyzed"], 2)
            self.assertTrue(report["engine"]["id"])
            self.assertEqual(len(report["games"][0]["moves"]), 2)
            self.assertEqual(report["pychess_checkout_commit_sha"], report["engine_source_commit_sha"])

    def test_repetition_claim_history_survives_after_move_analysis(self):
        game = _parse_one(
            '[Event "repetition"]\n[GameId "repeat-1"]\n[White "PyChess"]\n'
            '[Black "Other"]\n[Result "*"]\n\n'
            '1. Nf3 Nf6 2. Ng1 Ng8 3. Nf3 Nf6 4. Ng1 Ng8 5. e4 *\n'
        )
        record = _analyze_one_game(FakeEngine(), game, 1, "repetition.pgn", _args())
        self.assertEqual(record["status"], "completed")
        ninth_ply = record["moves"][8]
        self.assertIn("threefold_repetition", ninth_ply["claimable_draws_before"])

    def test_non_standard_variant_is_rejected(self):
        game = _parse_one(
            '[Event "variant"]\n[Variant "Atomic"]\n[Result "*"]\n\n1. e4 *\n'
        )
        record = _analyze_one_game(FakeEngine(), game, 1, "variant.pgn", _args())
        self.assertEqual(record["status"], "unsupported_variant")
        self.assertEqual(record["moves"], [])


class TestChessRegressionClassifier(unittest.TestCase):
    def test_missed_draw_requires_pre_move_claim_and_nonwinning_after_score(self):
        result = classify_move({
            "cp_loss": 250,
            "analysis_quality": {"status": "stable", "depths_match": True},
            "claimable_draws_before": ["threefold_repetition"],
            "score_after": {"kind": "cp", "value_cp": -35},
        })
        self.assertEqual(result["category"], "missed_draw")
        self.assertEqual(result["confidence"], "medium")

    def test_no_missed_draw_label_without_claimable_rule_evidence(self):
        result = classify_move({
            "cp_loss": 250,
            "analysis_quality": {"status": "stable", "depths_match": True},
            "claimable_draws_before": [],
            "score_after": {"kind": "cp", "value_cp": -35},
        })
        self.assertEqual(result["category"], "unknown")

    def test_piece_hanging_requires_reply_and_material_evidence(self):
        result = classify_move({
            "cp_loss": 260,
            "analysis_quality": {"status": "stable"},
            "best_reply_facts": {
                "capture": True,
                "captured_piece_type": "ROOK",
                "move_uci": "d8d4",
            },
            "pv_material_loss_cp_after_two_plies": 500,
        })
        self.assertEqual(result["category"], "piece_hanging")
        self.assertEqual(result["confidence"], "medium")

    def test_missed_tactic_requires_forcing_reference_alternative(self):
        result = classify_move({
            "cp_loss": 250,
            "analysis_quality": {"status": "stable"},
            "played_move_uci": "a2a3",
            "played_move_facts": {"capture": False, "gives_check": False, "promotion": None},
            "best_move_uci": "d4d5",
            "best_move_facts": {"move_uci": "d4d5", "capture": True},
        })
        self.assertEqual(result["category"], "missed_tactic")

    def test_large_loss_without_causal_evidence_remains_unknown(self):
        result = classify_move({
            "cp_loss": 500,
            "analysis_quality": {"status": "stable"},
            "played_move_facts": {},
            "best_move_facts": {},
            "best_reply_facts": {},
        })
        self.assertEqual(result["category"], "unknown")
        self.assertEqual(result["confidence"], "low")

    def test_incomparable_or_terminal_analysis_is_not_mislabeled_as_cause(self):
        result = classify_move({
            "cp_loss": None,
            "mate_transition": "delivered_checkmate",
            "analysis_quality": {"status": "incomparable"},
        })
        self.assertEqual(result["category"], "unknown")

    def test_report_classification_does_not_change_raw_move_fields(self):
        raw = {
            "games": [{
                "game_id": "g1",
                "moves": [{
                    "cp_loss": 40,
                    "analysis_quality": {"status": "stable"},
                }],
            }]
        }
        result = classify_report(raw)
        self.assertNotIn("classification", raw["games"][0]["moves"][0])
        self.assertEqual(
            result["games"][0]["moves"][0]["classification"]["category"],
            "unknown",
        )
        self.assertEqual(result["classification"]["category_counts"]["unknown"], 1)


if __name__ == "__main__":
    unittest.main()
