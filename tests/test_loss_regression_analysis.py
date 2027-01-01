from __future__ import annotations

import io
import json
from argparse import Namespace
import subprocess
import sys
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
    }
    values.update(overrides)
    return Namespace(**values)


def _parse_one(pgn_text):
    game = chess.pgn.read_game(io.StringIO(pgn_text))
    if game is None:
        raise AssertionError("test PGN did not parse")
    return game


def _collapse_move(ply, side, cp_loss, quality="not_checked"):
    return {
        "ply": ply,
        "side": side,
        "cp_loss": cp_loss,
        "analysis_quality": {"status": quality, "depths_match": True},
        "score_before": {"kind": "cp", "value_cp": 100},
        "score_after": {"kind": "cp", "value_cp": 100 - cp_loss},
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
