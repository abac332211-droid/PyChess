from __future__ import annotations

import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import chess

from tools.aggregate_loss_regressions import (
    _atomic_write_pair as agg_atomic_write_pair,
    aggregate_reports,
    infer_game_phase,
    _normalize_position_key,
    _opening_key,
    _validate_fen_and_uci,
    _validate_move_evidence,
    _validate_score_evidence,
)
from tools.propose_engine_improvements import (
    _atomic_write_pair as prop_atomic_write_pair,
    generate_proposals,
    verify_code_targets,
)

ROOT = Path(__file__).resolve().parents[1]

# Verified legal White-to-move positions across Opening, Middlegame, and Endgame:
# 1) Opening (after 1. e4 e5 2. Nf3 Nc6, phase=24, ply=5): f3g5 hangs N to d8g5; best f3e5.
OPENING_WHITE_FEN = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3"
# 2) Middlegame (after 1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. c3? / 0-0, phase=22, ply=13): f3d4 hangs N to e5d4; best c4f7.
MIDDLEGAME_WHITE_FEN = "r1bq1rk1/ppp2ppp/2np1n2/2b1p3/2B1P3/2NP1N2/PPP2PPP/R1BQ1RK1 w - - 0 7"
# 3) Endgame (K+R vs K+R+P, phase=4, ply=61): e2c2 hangs R to c7c2; best e2e5.
ENDGAME_WHITE_FEN = "4k3/2r5/8/4p3/8/8/4R3/4K3 w - - 0 40"
# 4) Black-to-move opening after 1. e4:
OPENING_BLACK_FEN = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"


def _assert_legal_move(fen: str, uci: str) -> None:
    board = chess.Board(fen)
    move = chess.Move.from_uci(uci)
    if move not in board.legal_moves:
        raise AssertionError(f"Test fixture illegal move {uci} in FEN {fen}")


def _make_move(
    ply: int,
    side: str,
    fen_before: str,
    played: str,
    best: str,
    cp_loss: int | float | bool | str | None,
    *,
    severity: str = "major",
    quality: str = "stable",
    depths_match: bool = True,
    mate_transition: str | None = None,
    category: str | None = None,
    is_focus: bool | None = True,
    best_facts: dict | None = None,
    played_facts: dict | None = None,
    reply_facts: dict | None = None,
    pv_material_loss: int | None = None,
    best_lines_before: list | None = None,
    best_lines_after: list | None = None,
) -> dict:
    score_number: int | float = 500
    reported_loss_number: int | float = 0
    if isinstance(cp_loss, (int, float)) and not isinstance(cp_loss, bool):
        try:
            candidate_loss = float(cp_loss)
        except (OverflowError, ValueError, TypeError):
            candidate_loss = float("inf")
        if math.isfinite(candidate_loss) and 0 <= candidate_loss <= 10000:
            if isinstance(cp_loss, float) and not cp_loss.is_integer():
                score_number = 500.0
                reported_loss_number = candidate_loss
            else:
                score_number = 500
                reported_loss_number = int(candidate_loss)
    score_before = {"kind": "cp", "value_cp": score_number, "perspective": side}
    score_after = {
        "kind": "cp",
        "value_cp": score_number - reported_loss_number,
        "perspective": side,
    }
    score_delta = score_after["value_cp"] - score_before["value_cp"]
    derived_loss = max(0.0, -score_delta)
    score_transition = (
        "advantage_to_disadvantage"
        if score_before["value_cp"] >= 100 and score_after["value_cp"] <= -100
        else "advantage_to_draw_or_worse"
        if score_before["value_cp"] >= 100 and score_after["value_cp"] <= 0
        else None
    )
    item = {
        "ply": ply,
        "side": side,
        "fen_before": fen_before,
        "played_move_uci": played,
        "best_move_uci": best,
        "cp_loss": cp_loss,
        "score_before": score_before,
        "score_after": score_after,
        "score_perspective": side,
        "score_delta_cp": score_delta,
        "score_transition": score_transition,
        "severity": severity,
        "mate_transition": mate_transition,
        "analysis_quality": {"status": quality, "depths_match": depths_match},
        "analysis_before": {"terminal": False, "score": score_before},
        "analysis_after": {"terminal": False, "score": score_after},
        "best_move_facts": best_facts or {},
        "played_move_facts": played_facts or {},
        "best_reply_facts": reply_facts or {},
        "best_lines_before": (
            best_lines_before if best_lines_before is not None else [{"pv_uci": [best]}]
        ),
        "best_lines_after": best_lines_after or [],
        "pv_material_loss_cp_after_two_plies": pv_material_loss,
    }
    if is_focus is not None:
        item["is_focus_player"] = is_focus
    if category is not None:
        item["classification"] = {
            "category": category,
            "confidence": "medium",
            "evidence": [],
            "limitation": "fixture",
        }
    return item


def _make_game(
    game_id: str,
    moves: list[dict],
    *,
    result: str = "0-1",
    white: str = "PyChess",
    black: str = "Stockfish",
    headers: dict | None = None,
    start_fen: str = chess.STARTING_FEN,
    collapse: dict | None = None,
) -> dict:
    return {
        "game_id": game_id,
        "status": "completed",
        "result": result,
        "white": white,
        "black": black,
        "headers": headers or {"White": white, "Black": black, "Result": result},
        "start_fen": start_fen,
        "collapse": collapse or {},
        "moves": moves,
    }


def _valid_category_entry(**overrides) -> dict:
    base = {
        "category": "piece_hanging",
        "occurrences": 3,
        "independent_games_affected": 3,
        "independent_positions_affected": 3,
        "independent_openings_affected": 3,
        "single_game_concentration_share": 0.34,
        "single_opening_concentration_share": 0.34,
        "cp_count": 3,
        "mean_cp": 250.0,
        "std_cp": 10.0,
        "median_cp": 250.0,
        "total_cp": 750.0,
        "mate_transition_count": 0,
        "instability_count": 0,
        "sample_positions": [],
    }
    base.update(overrides)
    return base


class TestAggregationHardening(unittest.TestCase):
    def test_phase_classifier_keeps_transitional_or_invalid_positions_unknown(self):
        transitional_fen = "r3k2r/8/8/8/8/8/6N1/R3K2Q w - - 0 20"
        self.assertTrue(chess.Board(transitional_fen).is_valid())
        self.assertEqual(infer_game_phase(chess.STARTING_FEN, 1), "opening")
        self.assertEqual(infer_game_phase(chess.STARTING_FEN, 17), "middlegame")
        self.assertEqual(infer_game_phase(ENDGAME_WHITE_FEN, 61), "endgame")
        self.assertEqual(infer_game_phase(transitional_fen, 40), "unknown")
        self.assertEqual(infer_game_phase("not a FEN", 40), "unknown")
        self.assertEqual(infer_game_phase(chess.STARTING_FEN, 0), "unknown")

    def test_position_identity_ignores_unusable_en_passant_target(self):
        pinned_ep = "k3r3/8/8/3pP3/8/8/8/4K3 w - d6 0 1"
        no_ep = "k3r3/8/8/3pP3/8/8/8/4K3 w - - 0 1"
        board = chess.Board(pinned_ep)
        self.assertTrue(board.is_valid())
        self.assertFalse(board.has_legal_en_passant())
        self.assertEqual(_normalize_position_key(pinned_ep), _normalize_position_key(no_ep))

    def test_move_evidence_rejects_board_missing_opponent_king(self):
        invalid_fen = "8/8/8/8/8/8/4P3/4K3 w - - 0 1"
        fen_ok, uci_ok, _piece = _validate_fen_and_uci(invalid_fen, "e2e4")
        self.assertFalse(fen_ok)
        self.assertFalse(uci_ok)
        self.assertFalse(_validate_move_evidence(
            invalid_fen,
            {"side": "white", "played_move_uci": "e2e4"},
        ))

    def test_logical_game_identity_ignores_player_result_and_source_metadata(self):
        move_a = _make_move(1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 150, category="missed_tactic")
        move_b = _make_move(1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 150, category="missed_tactic")
        first = _make_game(
            "source-a:1", [move_a], result="1-0", white="Alice", black="Bob",
            headers={"White": "Alice", "Black": "Bob", "Result": "1-0", "Event": "Open A", "Date": "2026.01.01"},
        )
        reimported = _make_game(
            "source-b:9", [move_b], result="0-1", white="Player One", black="Player Two",
            headers={"White": "Player One", "Black": "Player Two", "Result": "0-1", "Event": "Copied PGN", "Site": "Online"},
        )
        agg = aggregate_reports(
            [{"games": [first]}, {"games": [reimported]}],
            report_labels=["source-a.pgn.json", "renamed-copy.pgn.json"],
        )
        self.assertEqual(agg["raw_metrics"]["games_unique_records_processed"], 1)
        self.assertEqual(agg["raw_metrics"]["duplicate_game_records_skipped"], 1)
        self.assertEqual(agg["raw_metrics"]["reanalyzed_same_game_records"], 0)
        self.assertEqual(agg["raw_metrics"]["eligible_logical_games_count"], 1)
        self.assertEqual(agg["raw_metrics"]["conflicting_logical_game_outcome_records"], 2)
        self.assertIsNone(agg["derived_metrics"]["baseline_side_outcome_score"])

    def test_independent_games_with_same_result_and_ply_count_remain_distinct(self):
        first = _make_game(
            "game-a",
            [_make_move(1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 150, category="missed_tactic")],
            result="1-0",
        )
        second = _make_game(
            "game-b",
            [_make_move(1, "white", chess.STARTING_FEN, "c2c4", "d2d4", 150, category="missed_tactic")],
            result="1-0",
        )
        agg = aggregate_reports([{"games": [first, second]}])
        self.assertEqual(agg["raw_metrics"]["games_unique_records_processed"], 2)
        self.assertEqual(agg["raw_metrics"]["eligible_logical_games_count"], 2)

    def test_same_game_id_across_files_kept_separate_while_exact_duplicate_skipped(self):
        g_a = _make_game("1", [_make_move(1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 150, category="missed_tactic")], result="0-1")
        g_b = _make_game("1", [_make_move(1, "white", chess.STARTING_FEN, "c2c4", "e2e4", 200, category="missed_tactic")], result="1-0")
        r1 = {"configuration": {"depth": 8}, "games": [g_a]}
        r2 = {"configuration": {"depth": 8}, "games": [g_b]}
        r1_dup = {"configuration": {"depth": 8}, "games": [g_a]}

        agg = aggregate_reports([r1, r2, r1_dup], report_labels=["a.json", "b.json", "a_copy.json"])
        self.assertEqual(agg["raw_metrics"]["duplicate_reports_skipped"], 1)
        self.assertEqual(agg["raw_metrics"]["games_unique_records_processed"], 2)
        cat = agg["derived_metrics"]["ranked_categories"][0]
        self.assertEqual(cat["occurrences"], 2)
        self.assertEqual(cat["independent_games_affected"], 2)

    def test_same_game_with_different_analysis_settings_not_dropped_and_not_double_counted(self):
        identical_move_analysis = _make_move(
            1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 120, category="missed_tactic"
        )
        g_d8 = _make_game("g1", [dict(identical_move_analysis)])
        g_d12 = _make_game("g1", [dict(identical_move_analysis)])
        r_d8 = {
            "configuration": {"depth": 8, "threads": 1, "hash_mb": 32},
            "engine": {"id": {"name": "Stockfish", "version": "19"}, "options": {"Threads": 1, "Hash": 32}},
            "input": {"sha256": "same-pgn"},
            "games": [g_d8],
        }
        r_d12 = {
            "configuration": {"depth": 12, "threads": 1, "hash_mb": 32},
            "engine": {"id": {"name": "Stockfish", "version": "19"}, "options": {"Threads": 1, "Hash": 32}},
            "input": {"sha256": "same-pgn"},
            "games": [g_d12],
        }

        agg = aggregate_reports([r_d8, r_d12])
        self.assertEqual(agg["raw_metrics"]["duplicate_reports_skipped"], 0)
        self.assertEqual(agg["raw_metrics"]["duplicate_game_records_skipped"], 0)
        self.assertEqual(agg["raw_metrics"]["games_unique_records_processed"], 2)
        self.assertEqual(agg["raw_metrics"]["reanalyzed_same_game_records"], 1)
        self.assertEqual(agg["raw_metrics"]["eligible_logical_games_count"], 1)
        self.assertEqual(agg["raw_metrics"]["duplicate_game_records_skipped"], 0)
        samples = agg["derived_metrics"]["ranked_categories"][0]["sample_positions"]
        self.assertEqual(
            {s["analysis_provenance"]["configuration"]["depth"] for s in samples},
            {8, 12},
        )
        self.assertTrue(all(s["analysis_provenance"]["engine"]["id"]["version"] == "19" for s in samples))
        cat = agg["derived_metrics"]["ranked_categories"][0]
        self.assertEqual(cat["occurrences"], 2)
        self.assertEqual(cat["independent_games_affected"], 1)

    def test_reanalysis_with_source_specific_game_ids_is_one_logical_game(self):
        moves_a = [_make_move(1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 120, category="missed_tactic")]
        moves_b = [_make_move(1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 180, category="missed_tactic")]
        headers = {"White": "PyChess", "Black": "Stockfish", "Result": "0-1"}
        g_a = _make_game("games-a.pgn:1", moves_a, headers=headers)
        g_b = _make_game("games-b.pgn:9", moves_b, headers=headers)

        agg = aggregate_reports([
            {"configuration": {"depth": 8}, "games": [g_a]},
            {"configuration": {"depth": 12}, "games": [g_b]},
        ])
        self.assertEqual(agg["raw_metrics"]["games_unique_records_processed"], 2)
        self.assertEqual(agg["raw_metrics"]["reanalyzed_same_game_records"], 1)
        self.assertEqual(agg["raw_metrics"]["eligible_logical_games_count"], 1)
        self.assertEqual(
            agg["derived_metrics"]["ranked_categories"][0]["independent_games_affected"],
            1,
        )

    def test_distinct_raw_score_evidence_for_same_analysis_is_not_deduplicated(self):
        first_move = _make_move(
            1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 200,
            category="missed_tactic",
        )
        second_move = json.loads(json.dumps(first_move))
        second_move["score_before"]["value_cp"] = 600
        second_move["score_after"]["value_cp"] = 400
        second_move["analysis_before"]["score"] = second_move["score_before"]
        second_move["analysis_after"]["score"] = second_move["score_after"]

        game_a = _make_game("source-a:1", [first_move])
        game_b = _make_game("source-b:9", [second_move])
        for ordered_games in ([game_a, game_b], [game_b, game_a]):
            agg = aggregate_reports([{
                "configuration": {"depth": 10, "threads": 1},
                "games": ordered_games,
            }])
            metrics = agg["raw_metrics"]
            category = agg["derived_metrics"]["ranked_categories"][0]
            self.assertEqual(metrics["games_unique_records_processed"], 2)
            self.assertEqual(metrics["duplicate_game_records_skipped"], 0)
            self.assertEqual(metrics["reanalyzed_same_game_records"], 1)
            self.assertEqual(metrics["eligible_logical_games_count"], 1)
            self.assertEqual(category["independent_games_affected"], 1)
            self.assertEqual(metrics["data_quality"]["invalid_score_record_count"], 0)

    def test_conflicting_played_or_best_move_facts_reach_validation(self):
        base_move = _make_move(
            1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 200,
            category="missed_tactic",
        )
        forged_variants = (
            ("played_move_facts", {"move_uci": "e2e4", "capture": True}),
            ("best_move_facts", {"move_uci": "d2d4", "capture": True}),
        )
        for field_name, forged_facts in forged_variants:
            bad_move = json.loads(json.dumps(base_move))
            bad_move[field_name] = forged_facts
            valid_game = _make_game("analysis-valid", [base_move])
            invalid_game = _make_game("analysis-forged", [bad_move])
            for ordered_games in ([valid_game, invalid_game], [invalid_game, valid_game]):
                agg = aggregate_reports([{"games": ordered_games}])
                metrics = agg["raw_metrics"]
                self.assertEqual(metrics["games_unique_records_processed"], 2)
                self.assertEqual(metrics["duplicate_game_records_skipped"], 0)
                self.assertEqual(metrics["reanalyzed_same_game_records"], 1)
                self.assertEqual(metrics["eligible_logical_games_count"], 1)
                self.assertEqual(metrics["data_quality"]["invalid_move_fact_count"], 1)
                self.assertEqual(metrics["critical_events_total"], 1)

    def test_reply_facts_and_pv_evidence_changes_are_not_silently_deduplicated(self):
        base_move = _make_move(
            5, "white", OPENING_WHITE_FEN, "f3g5", "f3e5", 200,
            category="piece_hanging",
            played_facts={"move_uci": "f3g5", "capture": False},
            best_facts={
                "move_uci": "f3e5",
                "capture": True,
                "captured_piece_type": "PAWN",
            },
            reply_facts={
                "move_uci": "d8g5",
                "capture": True,
                "captured_piece_type": "KNIGHT",
            },
            pv_material_loss=300,
            best_lines_before=[{"pv_uci": ["f3e5"]}],
            best_lines_after=[{"pv_uci": ["d8g5", "a2a3"]}],
        )
        variants = (
            (
                "best_reply_facts",
                {"best_reply_facts": {
                    "move_uci": "d8g5",
                    "capture": True,
                    "captured_piece_type": "PAWN",
                }},
                1,
            ),
            (
                "best_lines_before",
                {"best_lines_before": [
                    {"pv_uci": ["f3e5"]},
                    {"pv_uci": ["f3d4"]},
                ]},
                0,
            ),
            (
                "best_lines_after",
                {"best_lines_after": [{"pv_uci": ["d8g5", "a2a4"]}]},
                0,
            ),
            (
                "pv_material_loss_cp_after_two_plies",
                {"pv_material_loss_cp_after_two_plies": 200},
                1,
            ),
        )
        for changed_field, updates, expected_invalid_count in variants:
            changed_move = json.loads(json.dumps(base_move))
            changed_move.update(updates)
            valid_game = _make_game("analysis-a", [base_move])
            changed_game = _make_game("analysis-b", [changed_move])
            for ordered_games in ([valid_game, changed_game], [changed_game, valid_game]):
                agg = aggregate_reports([{"games": ordered_games}])
                metrics = agg["raw_metrics"]
                self.assertEqual(metrics["games_unique_records_processed"], 2, changed_field)
                self.assertEqual(metrics["duplicate_game_records_skipped"], 0, changed_field)
                self.assertEqual(metrics["reanalyzed_same_game_records"], 1, changed_field)
                self.assertEqual(metrics["eligible_logical_games_count"], 1, changed_field)
                self.assertEqual(
                    metrics["data_quality"]["invalid_move_fact_count"],
                    expected_invalid_count,
                    changed_field,
                )
                self.assertEqual(
                    metrics["critical_events_total"],
                    2 - expected_invalid_count,
                    changed_field,
                )
                categories = agg["derived_metrics"]["ranked_categories"]
                self.assertTrue(categories, changed_field)
                self.assertEqual(categories[0]["independent_games_affected"], 1, changed_field)

    def test_score_perspective_and_draw_claim_evidence_affect_analysis_identity(self):
        first_move = _make_move(
            1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 200,
            category="missed_tactic",
        )
        # Absence of this optional field is accepted; its presence is validated.
        first_move.pop("score_perspective")
        second_move = json.loads(json.dumps(first_move))
        second_move["score_perspective"] = "white"
        second_move["claimable_draws_before"] = ["threefold_repetition"]
        second_move["claimable_draws_after"] = ["fifty_move_rule"]
        game_a = _make_game("source-a:1", [first_move])
        game_b = _make_game("source-b:9", [second_move])

        for ordered_games in ([game_a, game_b], [game_b, game_a]):
            agg = aggregate_reports([{"games": ordered_games}])
            metrics = agg["raw_metrics"]
            self.assertEqual(metrics["games_unique_records_processed"], 2)
            self.assertEqual(metrics["duplicate_game_records_skipped"], 0)
            self.assertEqual(metrics["reanalyzed_same_game_records"], 1)
            self.assertEqual(metrics["eligible_logical_games_count"], 1)
            self.assertEqual(metrics["data_quality"]["invalid_score_record_count"], 0)
            self.assertEqual(metrics["critical_events_total"], 2)
            self.assertEqual(
                agg["derived_metrics"]["ranked_categories"][0]["independent_games_affected"],
                1,
            )

    def test_input_order_invariance_across_permutation(self):
        r1 = {"configuration": {"depth": 8}, "games": [_make_game("g1", [_make_move(1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 150, category="missed_tactic")], result="0-1")]}
        r2 = {"configuration": {"depth": 8}, "games": [_make_game("g2", [_make_move(13, "white", MIDDLEGAME_WHITE_FEN, "a2a3", "d3d4", 250, category="piece_hanging")], result="1-0")]}

        agg_ab = aggregate_reports([r1, r2], report_labels=["r1.json", "r2.json"])
        agg_ba = aggregate_reports([r2, r1], report_labels=["r2.json", "r1.json"])
        agg_ab.pop("generated_at_utc")
        agg_ba.pop("generated_at_utc")
        self.assertEqual(agg_ab, agg_ba)

    def test_duplicate_ply_rejects_entire_game_instead_of_double_counting(self):
        first = _make_move(5, "white", chess.STARTING_FEN, "e2e4", "d2d4", 180)
        duplicate = _make_move(5, "white", chess.STARTING_FEN, "c2c4", "d2d4", 220)
        agg = aggregate_reports([{"games": [_make_game("duplicate-ply", [first, duplicate])]}])
        self.assertEqual(agg["raw_metrics"]["duplicate_move_plies_rejected"], 1)
        self.assertEqual(agg["raw_metrics"]["malformed_games_skipped"], 1)
        self.assertEqual(agg["raw_metrics"]["critical_events_total"], 0)

    def test_white_and_black_errors_are_attributed_to_the_move_side(self):
        white_move = _make_move(5, "white", OPENING_WHITE_FEN, "f3g5", "f3e5", 180)
        black_move = _make_move(6, "black", OPENING_BLACK_FEN, "e7e5", "c7c5", 190)
        game = _make_game("both-sides", [white_move, black_move], result="1-0")
        agg = aggregate_reports([{"games": [game]}])
        by_side = agg["derived_metrics"]["by_side"]
        self.assertEqual(by_side["white"]["count"], 1)
        self.assertEqual(by_side["black"]["count"], 1)
        self.assertEqual(by_side["white"]["independent_games_affected"], 1)
        self.assertEqual(by_side["black"]["independent_games_affected"], 1)

    def test_game_without_reviewable_errors_remains_valid_with_zero_events(self):
        quiet = _make_move(
            1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 0,
            severity="below_review",
        )
        agg = aggregate_reports([{"games": [_make_game("no-errors", [quiet])]}])
        self.assertEqual(agg["raw_metrics"]["eligible_logical_games_count"], 1)
        self.assertEqual(agg["raw_metrics"]["critical_events_total"], 0)
        self.assertEqual(agg["derived_metrics"]["ranked_categories"], [])

    def test_missing_or_invalid_ply_is_not_counted_as_traceable_error(self):
        missing = _make_move(0, "white", chess.STARTING_FEN, "e2e4", "d2d4", 180)
        invalid = _make_move(1, "white", chess.STARTING_FEN, "c2c4", "d2d4", 180)
        invalid["ply"] = "1"
        agg = aggregate_reports([{"games": [
            _make_game("missing-ply", [missing]),
            _make_game("invalid-ply", [invalid]),
        ]}])
        self.assertEqual(agg["raw_metrics"]["critical_events_total"], 0)
        self.assertEqual(agg["raw_metrics"]["data_quality"]["malformed_moves_skipped"], 2)

    def test_cp_loss_float_overflow_negative_bool_and_invalid_values(self):
        moves = [
            _make_move(1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 125.5, severity="review", category="missed_tactic"),
            _make_move(2, "black", OPENING_BLACK_FEN, "d7d5", "e7e5", 174.5, severity="review", category="missed_tactic"),
            _make_move(13, "white", MIDDLEGAME_WHITE_FEN, "a2a3", "d3d4", -50, severity="review", category="missed_tactic"),
            _make_move(15, "white", MIDDLEGAME_WHITE_FEN, "h2h3", "d3d4", True, severity="review", category="missed_tactic"),
            _make_move(17, "white", MIDDLEGAME_WHITE_FEN, "b2b3", "d3d4", 10**400, severity="review", category="missed_tactic"),
            _make_move(19, "white", MIDDLEGAME_WHITE_FEN, "g2g3", "d3d4", None, severity="review", category="missed_tactic"),
        ]
        agg = aggregate_reports([{"games": [_make_game("g-types", moves)]}])
        dq = agg["raw_metrics"]["data_quality"]
        self.assertEqual(dq["negative_cp_loss_count"], 1)
        self.assertEqual(dq["invalid_cp_loss_count"], 2)
        self.assertEqual(dq["missing_cp_loss_count"], 1)

        cat = agg["derived_metrics"]["ranked_categories"][0]
        self.assertEqual(cat["cp_count"], 2)
        self.assertAlmostEqual(cat["mean_cp"], 150.0, places=2)
        self.assertAlmostEqual(cat["total_cp"], 300.0, places=2)
        self.assertIsNotNone(cat["std_cp"])

    def test_aggregator_recomputes_cp_loss_instead_of_trusting_reported_value(self):
        move = _make_move(
            5, "white", OPENING_WHITE_FEN, "f3g5", "f3e5", 0,
            category="unknown",
            played_facts={"move_uci": "f3g5", "capture": False},
            best_facts={"move_uci": "f3e5", "capture": True},
            best_lines_before=[{"pv_uci": ["f3e5"]}],
        )
        move["score_before"]["value_cp"] = 500
        move["score_after"]["value_cp"] = 250
        move["analysis_before"]["score"] = move["score_before"]
        move["analysis_after"]["score"] = move["score_after"]
        move["score_delta_cp"] = -250
        move["cp_loss"] = 0
        move["severity"] = "below_review"
        result = aggregate_reports([{"games": [_make_game("forged-cp-loss", [move])]}])
        category = result["derived_metrics"]["ranked_categories"][0]
        self.assertEqual(category["mean_cp"], 250.0)
        self.assertEqual(result["raw_metrics"]["score_metadata_mismatches"], 1)

    def test_aggregator_rejects_score_perspective_mismatch(self):
        move = _make_move(
            1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 200,
            category="missed_tactic",
        )
        move["score_after"]["perspective"] = "black"
        move["analysis_after"]["score"] = move["score_after"]
        result = aggregate_reports([{"games": [_make_game("wrong-score-pov", [move])]}])
        self.assertEqual(result["raw_metrics"]["critical_events_total"], 0)
        self.assertEqual(result["raw_metrics"]["data_quality"]["invalid_score_record_count"], 1)

    def test_focus_only_fails_closed_when_focus_metadata_is_missing(self):
        g_missing = _make_game(
            "g-no-meta",
            [_make_move(1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 200, is_focus=None, category="missed_tactic")],
        )
        agg = aggregate_reports([{"games": [g_missing]}], focus_only=True)
        self.assertEqual(agg["raw_metrics"]["missing_focus_metadata_games"], 1)
        self.assertEqual(agg["raw_metrics"]["critical_events_total"], 0)
        self.assertEqual(agg["raw_metrics"]["eligible_logical_games_count"], 0)

    def test_focus_only_rejects_inconsistent_flags_within_a_player_side(self):
        game = _make_game(
            "focus-inconsistent-flags",
            [
                _make_move(1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 150, is_focus=True, category="missed_tactic"),
                _make_move(3, "white", OPENING_WHITE_FEN, "f3g5", "f3e5", 160, is_focus=False, category="missed_tactic"),
                _make_move(2, "black", OPENING_BLACK_FEN, "e7e5", "c7c5", 170, is_focus=False, category="missed_tactic"),
            ],
        )
        agg = aggregate_reports([{"games": [game]}], focus_only=True)
        self.assertEqual(agg["raw_metrics"]["missing_focus_metadata_games"], 1)
        self.assertEqual(agg["raw_metrics"]["eligible_logical_games_count"], 0)
        self.assertEqual(agg["raw_metrics"]["critical_events_total"], 0)

    def test_focus_only_rejects_duplicate_player_names_in_both_headers(self):
        game = _make_game(
            "focus-ambiguous-headers",
            [
                _make_move(1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 150, is_focus=True, category="missed_tactic"),
                _make_move(2, "black", OPENING_BLACK_FEN, "e7e5", "c7c5", 170, is_focus=True, category="missed_tactic"),
            ],
            white="Alex",
            black=" alex ",
            headers={"White": "Alex", "Black": " alex ", "Result": "0-1"},
        )
        agg = aggregate_reports(
            [{"configuration": {"focus_player": "ALEX"}, "games": [game]}],
            focus_only=True,
        )
        self.assertEqual(agg["raw_metrics"]["missing_focus_metadata_games"], 1)
        self.assertEqual(agg["raw_metrics"]["eligible_logical_games_count"], 0)
        self.assertEqual(agg["raw_metrics"]["critical_events_total"], 0)

    def test_aggregator_recomputes_stored_classification_from_raw_evidence(self):
        move = _make_move(
            1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 200,
            category="piece_hanging",
        )
        game = _make_game("spoofed-classification", [move])
        result = aggregate_reports([{"games": [game]}])
        categories = result["derived_metrics"]["ranked_categories"]
        self.assertEqual(len(categories), 1)
        self.assertEqual(categories[0]["category"], "unknown")
        self.assertEqual(result["raw_metrics"]["classification_label_mismatches"], 1)

    def test_aggregator_rejects_best_move_without_pre_move_pv_provenance(self):
        move = _make_move(
            1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 200,
            best_facts={},
            best_lines_before=[],
        )
        result = aggregate_reports([{"games": [_make_game("best-move-no-pv", [move])]}])
        self.assertEqual(result["raw_metrics"]["critical_events_total"], 0)
        self.assertEqual(result["raw_metrics"]["data_quality"]["invalid_move_fact_count"], 1)

    def test_aggregator_rejects_a_forged_capture_flag(self):
        move = _make_move(
            1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 200,
            category="missed_tactic",
            played_facts={"move_uci": "e2e4", "capture": False},
            best_facts={"move_uci": "d2d4", "capture": True},
            best_lines_before=[{"pv_uci": ["d2d4"]}],
        )
        result = aggregate_reports([{"games": [_make_game("forged-capture", [move])]}])
        self.assertEqual(result["raw_metrics"]["critical_events_total"], 0)
        self.assertEqual(result["raw_metrics"]["data_quality"]["invalid_move_fact_count"], 1)

    def test_aggregator_rejects_forged_reply_capture_after_played_move(self):
        move = _make_move(
            1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 200,
            category="piece_hanging",
            played_facts={"move_uci": "e2e4", "capture": False},
            best_facts={"move_uci": "d2d4", "capture": False},
            reply_facts={"move_uci": "e7e5", "capture": True, "captured_piece_type": "KNIGHT"},
            pv_material_loss=300,
            best_lines_before=[{"pv_uci": ["d2d4"]}],
            best_lines_after=[{"pv_uci": ["e7e5", "g1f3"]}],
        )
        result = aggregate_reports([{"games": [_make_game("forged-reply", [move])]}])
        self.assertEqual(result["raw_metrics"]["critical_events_total"], 0)
        self.assertEqual(result["raw_metrics"]["data_quality"]["invalid_move_fact_count"], 1)

    def test_aggregator_rejects_reply_facts_not_present_in_engine_pv(self):
        move = _make_move(
            1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 200,
            category="piece_hanging",
            played_facts={"move_uci": "e2e4", "capture": False},
            best_facts={"move_uci": "d2d4", "capture": False},
            reply_facts={"move_uci": "e7e5", "capture": False, "captured_piece_type": None},
            best_lines_before=[{"pv_uci": ["d2d4"]}],
            best_lines_after=[{"pv_uci": ["d7d5"]}],
        )
        result = aggregate_reports([{"games": [_make_game("reply-not-in-pv", [move])]}])
        self.assertEqual(result["raw_metrics"]["critical_events_total"], 0)
        self.assertEqual(result["raw_metrics"]["data_quality"]["invalid_move_fact_count"], 1)

    def test_aggregator_rejects_forged_two_ply_material_loss(self):
        move = _make_move(
            1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 200,
            category="piece_hanging",
            played_facts={"move_uci": "e2e4", "capture": False},
            best_facts={"move_uci": "d2d4", "capture": False},
            reply_facts={"move_uci": "e7e5", "capture": False, "captured_piece_type": None},
            pv_material_loss=500,
            best_lines_before=[{"pv_uci": ["d2d4"]}],
            best_lines_after=[{"pv_uci": ["e7e5", "g1f3"]}],
        )
        result = aggregate_reports([{"games": [_make_game("forged-material-loss", [move])]}])
        self.assertEqual(result["raw_metrics"]["critical_events_total"], 0)
        self.assertEqual(result["raw_metrics"]["data_quality"]["invalid_move_fact_count"], 1)

    def test_malformed_move_facts_are_skipped_before_classification(self):
        move = _make_move(
            1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 200,
            category=None,
        )
        move["played_move_facts"] = ["not", "an", "object"]
        game = _make_game("malformed-facts", [move])
        result = aggregate_reports([{"games": [game]}])
        self.assertEqual(result["raw_metrics"]["data_quality"]["malformed_moves_skipped"], 1)
        self.assertEqual(result["raw_metrics"]["critical_events_total"], 0)

    def test_high_unknown_share_downgrades_other_categories_in_aggregation(self):
        games = [
            _make_game(
                f"h{i}",
                [_make_move(
                    5, "white", OPENING_WHITE_FEN, "f3g5", "f3e5", 200,
                    category="piece_hanging",
                    played_facts={"move_uci": "f3g5", "capture": False, "gives_check": False},
                    best_facts={"move_uci": "f3e5", "capture": True},
                    reply_facts={
                        "move_uci": "d8g5",
                        "capture": True,
                        "captured_piece_type": "KNIGHT",
                    },
                    pv_material_loss=300,
                    best_lines_before=[{"pv_uci": ["f3e5"]}],
                    best_lines_after=[{"pv_uci": ["d8g5", "a2a3"]}],
                )],
                headers={"White": "PyChess", "Black": "SF", "Opening": f"Line-{i}"},
            )
            for i in range(5)
        ] + [
            _make_game(
                f"u{j}",
                [_make_move(
                    5, "white", OPENING_WHITE_FEN, "f3g5", "f3e5", 150,
                    category="unknown",
                    played_facts={"move_uci": "f3g5", "capture": False, "gives_check": False},
                )],
                headers={"White": "PyChess", "Black": "SF", "Opening": f"Unk-{j}"},
            )
            for j in range(6)
        ]
        agg = aggregate_reports([{"games": games}])
        self.assertGreaterEqual(agg["raw_metrics"]["unknown_share_of_critical_events"], 0.5)
        cats = {c["category"]: c for c in agg["derived_metrics"]["ranked_categories"]}
        self.assertEqual(cats["piece_hanging"]["pattern_confidence"]["level"], "low")
        self.assertFalse(cats["piece_hanging"]["pattern_confidence"]["calibrated"])

    def test_atomic_write_pair_rolls_back_json_if_markdown_replace_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            json_target = tmp / "report.json"
            md_target = tmp / "report.md"
            json_target.write_text('{"preserved": true}\n', encoding="utf-8")
            md_target.write_text("# Old MD\n", encoding="utf-8")

            calls = {"n": 0}
            real_replace = __import__("os").replace

            def fail_on_second(src, dst):
                calls["n"] += 1
                if calls["n"] == 2:
                    raise OSError("disk full on second replace")
                return real_replace(src, dst)

            with patch("tools.aggregate_loss_regressions.os.replace", side_effect=fail_on_second):
                with self.assertRaises(OSError):
                    agg_atomic_write_pair([('{"new": true}\n', json_target), ("# New MD\n", md_target)])

            self.assertEqual(json_target.read_text(encoding="utf-8"), '{"preserved": true}\n')
            self.assertEqual(md_target.read_text(encoding="utf-8"), "# Old MD\n")
            self.assertEqual(list(tmp.glob("*.tmp")), [])

    def test_aggregation_cli_generates_valid_json_and_markdown_and_blocks_input_overwrite(self):
        raw = {
            "games": [_make_game(
                "cli-agg",
                [_make_move(
                    5, "white", OPENING_WHITE_FEN, "f3g5", "f3e5", 210,
                    category="missed_tactic",
                    played_facts={"move_uci": "f3g5", "capture": False, "gives_check": False},
                    best_facts={"move_uci": "f3e5", "capture": True},
                    best_lines_before=[{"pv_uci": ["f3e5"]}],
                )],
            )]
        }
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            in_path = tmp / "in.json"
            out_json = tmp / "agg.json"
            in_path.write_text(json.dumps(raw), encoding="utf-8")

            proc_overwrite = subprocess.run(
                [sys.executable, str(ROOT / "tools" / "aggregate_loss_regressions.py"),
                 "--input", str(in_path), "--output", str(in_path)],
                cwd=ROOT, capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(proc_overwrite.returncode, 0)

            proc = subprocess.run(
                [sys.executable, str(ROOT / "tools" / "aggregate_loss_regressions.py"),
                 "--input", str(in_path), "--output", str(out_json)],
                cwd=ROOT, capture_output=True, text=True, check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            parsed = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(parsed["raw_metrics"]["critical_events_total"], 1)
            md_text = out_json.with_suffix(".md").read_text(encoding="utf-8")
            self.assertIn("PyChess Cross-Game Loss Regression Summary", md_text)
            self.assertIn("missed_tactic", md_text)
            self.assertEqual(list(tmp.glob("*.tmp")), [])


    def test_focus_player_matching_requires_exact_normalized_name(self):
        white_move = _make_move(1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 150, category="missed_tactic")
        black_move = _make_move(2, "black", OPENING_BLACK_FEN, "e7e5", "c7c5", 160, category="missed_tactic")
        game = _make_game(
            "focus-exact",
            [white_move, black_move],
            white="PyChess Pro",
            black="PyChess",
            headers={"White": "PyChess Pro", "Black": "PyChess", "Result": "0-1"},
        )
        agg = aggregate_reports(
            [{"configuration": {"focus_player": " pyCHESS "}, "games": [game]}],
            focus_only=True,
        )
        self.assertEqual(agg["raw_metrics"]["critical_events_total"], 1)
        category = agg["derived_metrics"]["ranked_categories"][0]
        self.assertEqual(category["sample_positions"][0]["side"], "black")

    def test_unhashable_malformed_fields_fail_closed_without_crashing(self):
        bad_status = _make_game(
            "bad-status",
            [_make_move(1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 200, category="missed_tactic")],
        )
        bad_status["status"] = ["completed"]

        bad_transition = _make_game(
            "bad-transition",
            [_make_move(1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 200, category="missed_tactic")],
        )
        bad_transition["moves"][0]["mate_transition"] = ["winning_mate_to_losing_mate"]

        bad_terminal = _make_game(
            "bad-terminal",
            [_make_move(1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 200, category="missed_tactic")],
        )
        bad_terminal["moves"][0]["analysis_before"]["terminal"] = "false"

        bad_category = _make_game(
            "bad-category",
            [_make_move(1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 200, category="missed_tactic")],
        )
        bad_category["moves"][0]["classification"]["category"] = ["piece_hanging"]

        agg = aggregate_reports([
            {"configuration": {"focus_player": []}, "games": [bad_category]},
            {"games": [bad_status]},
            {"games": [bad_transition]},
            {"games": [bad_terminal]},
            {"games": [bad_category]},
        ])
        self.assertEqual(agg["raw_metrics"]["malformed_reports_skipped"], 1)
        self.assertEqual(agg["raw_metrics"]["malformed_games_skipped"], 1)
        self.assertEqual(agg["raw_metrics"]["data_quality"]["malformed_moves_skipped"], 2)
        self.assertEqual(agg["raw_metrics"]["critical_events_total"], 1)
        self.assertEqual(agg["raw_metrics"]["unknown_events"], 1)

    def test_malformed_configuration_and_analysis_records_fail_closed(self):
        valid_game = _make_game(
            "malformed-analysis",
            [_make_move(1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 200, category="missed_tactic")],
        )
        malformed_nested = _make_game(
            "bad-nested",
            [_make_move(1, "white", chess.STARTING_FEN, "e2e4", "d2d4", 200, category="missed_tactic")],
        )
        malformed_nested["moves"][0]["analysis_before"] = ["not", "an", "object"]
        agg = aggregate_reports([
            {"configuration": [], "games": [valid_game]},
            {"games": [malformed_nested]},
        ])
        self.assertEqual(agg["raw_metrics"]["malformed_reports_skipped"], 1)
        self.assertEqual(agg["raw_metrics"]["data_quality"]["malformed_moves_skipped"], 1)
        self.assertEqual(agg["raw_metrics"]["critical_events_total"], 0)


class TestProposalsHardening(unittest.TestCase):
    def _three_legal_hanging_games_agg(
        self,
        *,
        same_opening: bool = False,
        unknown_count: int = 0,
        include_opening_tags: bool = True,
        same_eco: bool = False,
    ) -> dict:
        specs = [
            # (ply, fen, played_quiet, best_capture, reply_capture, captured_type, loss_cp, pv_mat_loss)
            (5, OPENING_WHITE_FEN, "f3g5", "f3e5", "d8g5", "KNIGHT", 250, 300),
            (13, MIDDLEGAME_WHITE_FEN, "f3d4", "c4f7", "e5d4", "KNIGHT", 260, 300),
            (61, ENDGAME_WHITE_FEN, "e2c2", "e2e5", "c7c2", "ROOK", 270, 500),
        ]
        games = []
        for i, (ply, fen, played, best, reply, cap_type, cp_loss, pv_loss) in enumerate(specs):
            second_pv_move = "e1f1" if fen == ENDGAME_WHITE_FEN else "a2a3"
            _assert_legal_move(fen, played)
            _assert_legal_move(fen, best)
            board_after = chess.Board(fen)
            board_after.push(chess.Move.from_uci(played))
            self.assertTrue(chess.Move.from_uci(reply) in board_after.legal_moves)

            headers = {"White": "PyChess", "Black": "SF"}
            if same_eco:
                headers.update({"ECO": "C20", "Opening": f"Display name variant {i}"})
            elif include_opening_tags:
                headers["Opening"] = "Same-Opening" if same_opening else f"Line-{i}"

            move_record = _make_move(
                ply, "white", fen, played, best, cp_loss,
                played_facts={"move_uci": played, "capture": False, "gives_check": False},
                best_facts={"move_uci": best, "capture": True},
                reply_facts={"move_uci": reply, "capture": True, "captured_piece_type": cap_type},
                pv_material_loss=pv_loss,
                best_lines_before=[{"pv_uci": [best]}],
                best_lines_after=[{"pv_uci": [reply, second_pv_move]}],
            )
            self.assertTrue(
                _validate_move_evidence(fen, move_record),
                f"Move/PV evidence invalid for fixture {i}: {move_record!r}",
            )
            score_valid, derived = _validate_score_evidence(
                move_record, "white",
                move_record["analysis_before"], move_record["analysis_after"],
            )
            self.assertTrue(
                score_valid,
                f"Score evidence invalid for fixture {i}: {move_record!r}",
            )
            self.assertEqual(derived["cp_loss"], cp_loss)
            games.append(
                _make_game(f"g{i}", [move_record], headers=headers)
            )
        for j in range(unknown_count):
            _assert_legal_move(MIDDLEGAME_WHITE_FEN, "a2a3")
            games.append(
                _make_game(
                    f"u{j}",
                    [_make_move(15 + j * 2, "white", MIDDLEGAME_WHITE_FEN, "a2a3", "h2h3", 140)],
                    headers={"White": "PyChess", "Black": "SF", "Opening": f"Unk-{j}"},
                )
            )
        # Feed the raw v1-shaped evidence directly to the aggregator. It
        # reclassifies from move facts itself; keep both analysis score records
        # because the aggregator verifies score provenance against them.
        legacy_report = {"schema_version": 1, "configuration": {}, "games": games}
        return aggregate_reports([legacy_report])

    def test_missing_opening_tags_do_not_infer_independence_from_move_prefixes(self):
        agg = self._three_legal_hanging_games_agg(include_opening_tags=False)
        category = agg["derived_metrics"]["ranked_categories"][0]
        self.assertEqual(category["independent_games_affected"], 3)
        self.assertEqual(category["independent_openings_affected"], 1)
        result = generate_proposals(agg, repo_root=ROOT)
        self.assertEqual(result["proposals"], [])
        self.assertTrue(any(
            "independent_openings 1 < 2" in item["reason"]
            for item in result["skipped_or_unmapped"]
        ))

    def test_ECO_family_overrides_display_name_variants(self):
        agg = self._three_legal_hanging_games_agg(same_eco=True)
        category = agg["derived_metrics"]["ranked_categories"][0]
        self.assertEqual(category["independent_openings_affected"], 1)
        self.assertEqual(
            _opening_key({"headers": {"ECO": "c20", "Opening": "Another Display Name"}}, []),
            "eco:C20",
        )

    def test_generate_proposals_validates_thresholds_types_and_std_cp_directly(self):
        valid_agg = self._three_legal_hanging_games_agg()
        with self.assertRaises(ValueError):
            generate_proposals(valid_agg, repo_root=ROOT, min_occurrences=0)
        with self.assertRaises(ValueError):
            generate_proposals(valid_agg, repo_root=ROOT, max_unknown_share=0.9, hard_block_unknown_share=0.5)
        with self.assertRaises(ValueError):
            generate_proposals({"derived_metrics": {"ranked_categories": "not-a-list"}}, repo_root=ROOT)

        for bad_entry in (
            _valid_category_entry(category=123),
            _valid_category_entry(category=""),
            _valid_category_entry(pattern_confidence={"level": "extreme"}),
            _valid_category_entry(std_cp=-1.0),
            _valid_category_entry(std_cp=float("nan")),
            _valid_category_entry(std_cp=float("inf")),
            _valid_category_entry(std_cp=True),
            _valid_category_entry(occurrences=1, cp_count=1, independent_games_affected=1,
                                  independent_positions_affected=1, independent_openings_affected=1,
                                  std_cp=5.0),  # std_cp invalid when cp_count < 2
        ):
            with self.subTest(bad_entry=bad_entry):
                with self.assertRaises(ValueError):
                    generate_proposals({
                        "raw_metrics": {
                            "critical_events_total": bad_entry["occurrences"],
                            "unknown_events": 0,
                            "unknown_share_of_critical_events": 0.0,
                        },
                        "derived_metrics": {"ranked_categories": [bad_entry]},
                    }, repo_root=ROOT)

    def test_proposal_input_rejects_unhashable_values_duplicate_categories_and_counter_mismatch(self):
        valid_agg = self._three_legal_hanging_games_agg()
        with self.assertRaises(ValueError):
            generate_proposals(valid_agg, repo_root=ROOT, unknown_gate_policy=[])

        bad_confidence = _valid_category_entry(pattern_confidence={"level": []})
        with self.assertRaises(ValueError):
            generate_proposals({
                "raw_metrics": {
                    "critical_events_total": 3,
                    "unknown_events": 0,
                    "unknown_share_of_critical_events": 0.0,
                },
                "derived_metrics": {"ranked_categories": [bad_confidence]},
            }, repo_root=ROOT)

        duplicate = _valid_category_entry()
        with self.assertRaisesRegex(ValueError, "duplicate category"):
            generate_proposals({
                "raw_metrics": {
                    "critical_events_total": 6,
                    "unknown_events": 0,
                    "unknown_share_of_critical_events": 0.0,
                },
                "derived_metrics": {"ranked_categories": [duplicate, dict(duplicate)]},
            }, repo_root=ROOT)

        with self.assertRaisesRegex(ValueError, "ranked category occurrences sum"):
            generate_proposals({
                "raw_metrics": {
                    "critical_events_total": 4,
                    "unknown_events": 0,
                    "unknown_share_of_critical_events": 0.0,
                },
                "derived_metrics": {"ranked_categories": [_valid_category_entry()]},
            }, repo_root=ROOT)

        unknown_entry = _valid_category_entry(category="unknown")
        with self.assertRaisesRegex(ValueError, "ranked unknown occurrences"):
            generate_proposals({
                "raw_metrics": {
                    "critical_events_total": 3,
                    "unknown_events": 1,
                    "unknown_share_of_critical_events": 1.0 / 3.0,
                },
                "derived_metrics": {"ranked_categories": [unknown_entry]},
            }, repo_root=ROOT)

    def test_cp_statistics_are_complete_for_the_number_of_cp_samples(self):
        incomplete_entries = [
            _valid_category_entry(std_cp=None),
            _valid_category_entry(median_cp=None),
            _valid_category_entry(total_cp=None),
        ]
        for entry in incomplete_entries:
            with self.subTest(entry=entry):
                with self.assertRaises(ValueError):
                    generate_proposals({
                        "raw_metrics": {
                            "critical_events_total": 3,
                            "unknown_events": 0,
                            "unknown_share_of_critical_events": 0.0,
                        },
                        "derived_metrics": {"ranked_categories": [entry]},
                    }, repo_root=ROOT)

    def test_unknown_share_contradiction_with_counts_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Inconsistent raw_metrics"):
            generate_proposals({
                "raw_metrics": {
                    "critical_events_total": 100,
                    "unknown_events": 0,
                    "unknown_share_of_critical_events": 0.9,
                },
                "derived_metrics": {"ranked_categories": []},
            }, repo_root=ROOT)
        with self.assertRaises(ValueError):
            generate_proposals({
                "raw_metrics": {
                    "critical_events_total": 5,
                    "unknown_events": 6,
                    "unknown_share_of_critical_events": 0.5,
                },
                "derived_metrics": {"ranked_categories": []},
            }, repo_root=ROOT)
        with self.assertRaises(ValueError):
            generate_proposals({
                "raw_metrics": {
                    "critical_events_total": 5,
                    "unknown_events": 2,
                    "unknown_share_of_critical_events": float("nan"),
                },
                "derived_metrics": {"ranked_categories": []},
            }, repo_root=ROOT)

    def test_concentration_shares_outside_unit_interval_are_rejected(self):
        for field in ("single_game_concentration_share", "single_opening_concentration_share"):
            for bad_val in (-0.1, 1.2, float("nan"), True, 10**400):
                with self.subTest(field=field, bad_val=bad_val):
                    agg = {
                        "raw_metrics": {"critical_events_total": 3, "unknown_events": 0, "unknown_share_of_critical_events": 0.0},
                        "derived_metrics": {"ranked_categories": [_valid_category_entry(**{field: bad_val})]},
                    }
                    with self.assertRaises(ValueError):
                        generate_proposals(agg, repo_root=ROOT)

    def test_missing_independent_openings_does_not_fall_back_to_positions(self):
        entry = _valid_category_entry()
        del entry["independent_openings_affected"]
        agg = {
            "raw_metrics": {"critical_events_total": 3, "unknown_events": 0, "unknown_share_of_critical_events": 0.0},
            "derived_metrics": {"ranked_categories": [entry]},
        }
        res = generate_proposals(agg, repo_root=ROOT, min_independent_openings=2)
        self.assertEqual(res["proposals"], [])
        self.assertIn("missing independent_openings_affected", res["skipped_or_unmapped"][0]["reason"])

    def test_inconsistent_event_counters_are_rejected(self):
        bad_cases = [
            _valid_category_entry(cp_count=4, occurrences=3),
            _valid_category_entry(cp_count=2, mate_transition_count=0, instability_count=0, occurrences=3),
            _valid_category_entry(cp_count=0, mean_cp=200.0, std_cp=None, mate_transition_count=3, occurrences=3),
            _valid_category_entry(independent_games_affected=5, occurrences=3),
        ]
        for entry in bad_cases:
            with self.subTest(entry=entry):
                agg = {
                    "raw_metrics": {"critical_events_total": 3, "unknown_events": 0, "unknown_share_of_critical_events": 0.0},
                    "derived_metrics": {"ranked_categories": [entry]},
                }
                with self.assertRaises(ValueError):
                    generate_proposals(agg, repo_root=ROOT)

    def test_cp_only_requires_sufficient_cp_count_and_mode_specific_spread(self):
        # Case A: 5 total occurrences (4 instability + 1 CP) -> cp_count=1 < min_occurrences=3 -> blocked.
        entry_low_cp_count = _valid_category_entry(
            category="piece_hanging",
            occurrences=5,
            independent_games_affected=5,
            independent_positions_affected=5,
            independent_openings_affected=5,
            single_game_concentration_share=0.2,
            single_opening_concentration_share=0.2,
            cp_count=1,
            std_cp=None,
            instability_count=4,
            by_mode={
                "cp": {"occurrences": 1, "independent_games_affected": 1, "independent_positions_affected": 1,
                       "independent_openings_affected": 1, "single_game_concentration_share": 1.0, "single_opening_concentration_share": 1.0},
                "mate": {"occurrences": 0, "independent_games_affected": 0, "independent_positions_affected": 0,
                         "independent_openings_affected": 0, "single_game_concentration_share": 0.0, "single_opening_concentration_share": 0.0},
                "instability": {"occurrences": 4, "independent_games_affected": 4, "independent_positions_affected": 4,
                                "independent_openings_affected": 4, "single_game_concentration_share": 0.25, "single_opening_concentration_share": 0.25},
            },
        )
        res_a = generate_proposals({
            "raw_metrics": {"critical_events_total": 5, "unknown_events": 0, "unknown_share_of_critical_events": 0.0},
            "derived_metrics": {"ranked_categories": [entry_low_cp_count]},
        }, repo_root=ROOT, min_occurrences=3)
        self.assertEqual(res_a["proposals"], [])

        # Case B: 3 CP events all in 1 game masked by 3 instability events in 3 other games -> blocked by by_mode["cp"]!
        entry_masked = _valid_category_entry(
            category="piece_hanging",
            occurrences=6,
            independent_games_affected=4,
            independent_positions_affected=4,
            independent_openings_affected=4,
            single_game_concentration_share=0.5,
            single_opening_concentration_share=0.5,
            cp_count=3,
            instability_count=3,
            by_mode={
                "cp": {"occurrences": 3, "independent_games_affected": 1, "independent_positions_affected": 2,
                       "independent_openings_affected": 1, "single_game_concentration_share": 1.0, "single_opening_concentration_share": 1.0},
                "mate": {"occurrences": 0, "independent_games_affected": 0, "independent_positions_affected": 0,
                         "independent_openings_affected": 0, "single_game_concentration_share": 0.0, "single_opening_concentration_share": 0.0},
                "instability": {"occurrences": 3, "independent_games_affected": 3, "independent_positions_affected": 3,
                                "independent_openings_affected": 3, "single_game_concentration_share": 0.34, "single_opening_concentration_share": 0.34},
            },
        )
        res_b = generate_proposals({
            "raw_metrics": {"critical_events_total": 6, "unknown_events": 0, "unknown_share_of_critical_events": 0.0},
            "derived_metrics": {"ranked_categories": [entry_masked]},
        }, repo_root=ROOT, min_occurrences=3, min_independent_games=3)
        self.assertEqual(res_b["proposals"], [])
        self.assertIn("cp.independent_games 1 < 3", res_b["skipped_or_unmapped"][0]["reason"])

    def test_path_traversal_and_unicode_error_handled_in_ast_verifier(self):
        check = verify_code_targets([{"file": "../outside.py", "symbols": ["foo"]}], ROOT)
        self.assertFalse(check["all_symbols_exist"])
        self.assertEqual(check["missing_targets"][0]["reason"], "path_escapes_repo_root")

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "bad.py").write_bytes(b"\xff\xfe\x00\x00")
            bad_utf8 = verify_code_targets([{"file": "bad.py", "symbols": ["x"]}], root)
            self.assertFalse(bad_utf8["all_symbols_exist"])
            self.assertEqual(bad_utf8["missing_targets"][0]["reason"], "ast_parse_failed:UnicodeDecodeError")

    def test_opening_concentration_and_epistemic_status_guards(self):
        agg_same_opening = self._three_legal_hanging_games_agg(same_opening=True)
        res = generate_proposals(agg_same_opening, repo_root=ROOT, min_independent_openings=2)
        self.assertEqual(res["proposals"], [])
        self.assertTrue(any("independent_openings 1 < 2" in s["reason"] for s in res["skipped_or_unmapped"]))

        agg_spread = self._three_legal_hanging_games_agg(same_opening=False)
        res_ok = generate_proposals(agg_spread, repo_root=ROOT, min_independent_openings=2)
        self.assertEqual(len(res_ok["proposals"]), 1)
        prop = res_ok["proposals"][0]
        self.assertNotEqual(prop["epistemic_status"], "confirmed_evidence_pattern")
        self.assertEqual(prop["mechanism_explanation_status"], "unverified_hypothesis_requires_reproduction")
        self.assertFalse(prop["ast_symbol_checks"]["ast_symbol_checks"][0]["semantic_verified"])
        self.assertFalse(prop["acceptance_and_rejection_criteria"]["acceptance_gate_executable_now"])

    def test_proposals_atomic_write_pair_reports_incomplete_rollback(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            json_target = tmp / "proposals.json"
            md_target = tmp / "proposals.md"
            json_target.write_text('{"preserved": true}\\n', encoding="utf-8")
            md_target.write_text("# Old\\n", encoding="utf-8")

            calls = {"n": 0}
            real_replace = __import__("os").replace

            def fail_second_and_rollback(src, dst):
                calls["n"] += 1
                if calls["n"] in {2, 3}:
                    raise OSError("disk failure during replacement/rollback")
                return real_replace(src, dst)

            with patch("tools.propose_engine_improvements.os.replace", side_effect=fail_second_and_rollback):
                with self.assertRaisesRegex(RuntimeError, "rollback/cleanup incomplete"):
                    prop_atomic_write_pair([
                        ('{"new": true}\\n', json_target),
                        ("# New\\n", md_target),
                    ])

            self.assertEqual(json_target.read_text(encoding="utf-8"), '{"new": true}\\n')
            self.assertEqual(md_target.read_text(encoding="utf-8"), "# Old\\n")
            self.assertEqual(list(tmp.glob("*.tmp")), [])

    def test_proposals_atomic_write_pair_rolls_back_on_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            json_target = tmp / "proposals.json"
            md_target = tmp / "proposals.md"
            json_target.write_text('{"preserved": true}\n', encoding="utf-8")
            md_target.write_text("# Old\n", encoding="utf-8")

            calls = {"n": 0}
            real_replace = __import__("os").replace

            def fail_second(src, dst):
                calls["n"] += 1
                if calls["n"] == 2:
                    raise OSError("disk full")
                return real_replace(src, dst)

            with patch("tools.propose_engine_improvements.os.replace", side_effect=fail_second):
                with self.assertRaises(OSError):
                    prop_atomic_write_pair([('{"new": true}\n', json_target), ("# New\n", md_target)])

            self.assertEqual(json_target.read_text(encoding="utf-8"), '{"preserved": true}\n')
            self.assertEqual(md_target.read_text(encoding="utf-8"), "# Old\n")
            self.assertEqual(list(tmp.glob("*.tmp")), [])

    def test_proposals_cli_rejects_collisions_and_generates_valid_json_and_markdown(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            agg_path = tmp / "agg.json"
            agg_path.write_text(json.dumps(self._three_legal_hanging_games_agg()), encoding="utf-8")

            # Collision with .md suffix:
            bad_md = tmp / "proposals.md"
            proc_bad_md = subprocess.run(
                [sys.executable, str(ROOT / "tools" / "propose_engine_improvements.py"),
                 "--input", str(agg_path), "--output", str(bad_md)],
                cwd=ROOT, capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(proc_bad_md.returncode, 0)
            self.assertFalse(bad_md.exists())

            # Collision with --input:
            proc_overwrite = subprocess.run(
                [sys.executable, str(ROOT / "tools" / "propose_engine_improvements.py"),
                 "--input", str(agg_path), "--output", str(agg_path)],
                cwd=ROOT, capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(proc_overwrite.returncode, 0)

            out_json = tmp / "proposals.json"
            out_md = tmp / "proposals-summary.md"
            proc_ok = subprocess.run(
                [sys.executable, str(ROOT / "tools" / "propose_engine_improvements.py"),
                 "--input", str(agg_path), "--output", str(out_json), "--markdown-output", str(out_md)],
                cwd=ROOT, capture_output=True, text=True, check=False,
            )
            self.assertEqual(proc_ok.returncode, 0, proc_ok.stderr + proc_ok.stdout)
            parsed = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertFalse(parsed["auto_apply_permitted"])
            self.assertEqual(len(parsed["proposals"]), 1)
            self.assertEqual(parsed["proposals"][0]["proposal_id"], "HYP-SEE-QUIESCE-01")
            self.assertFalse(parsed["proposals"][0]["acceptance_and_rejection_criteria"]["acceptance_gate_executable_now"])
            md_text = out_md.read_text(encoding="utf-8")
            self.assertIn("HYP-SEE-QUIESCE-01", md_text)
            self.assertIn("executable_now=False", md_text)
            self.assertEqual(list(tmp.glob("*.tmp")), [])


if __name__ == "__main__":
    unittest.main()