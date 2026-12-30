import unittest
from pathlib import Path
from unittest.mock import patch

from educational_arrows.server import (
    EngineBridge,
    _build_best_move_comparison,
    best_move_payload,
    best_move_score_text,
    classify_candidates,
    analyze_payload,
    legal_moves_for_square,
    parse_info_line,
    score_text,
    move_facts,
    play_payload,
    square_index,
)
from pychess_engine.position import Position, clone_position, move_to_uci, uci_to_move
from pychess_engine.search import SearchConfig, Searcher
from pychess_engine.syzygy import SYZYGY_AVAILABLE, SyzygyManager
from pychess_engine.tt import TranspositionTable
from educational_arrows.explain import (
    _capture_profiles,
    _position_with_turn,
    _protection_reasons,
    build_move_explanation,
)

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
BLACK_TO_MOVE = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR b KQkq - 0 1"
CHECKMATE = "7k/6Q1/5K2/8/8/8/8/8 b - - 0 1"
STALEMATE = "7k/5Q2/6K1/8/8/8/8/8 b - - 0 1"
PROMOTION = "7k/P7/8/8/8/8/8/7K w - - 0 1"


class EducationalArrowsTests(unittest.TestCase):
    def test_selected_piece_with_no_legal_moves_reports_zero_completed_depth(self):
        result = analyze_payload({"fen": START, "from": "c1", "depth": 3})
        self.assertEqual(result["requestedDepth"], 3)
        self.assertEqual(result["depth"], 0)
        self.assertEqual(result["legalMoveCount"], 0)
        self.assertEqual(result["moves"], [])
        self.assertEqual(result["startFen"], START)

    def test_selected_piece_analysis_exposes_search_telemetry(self):
        with patch("educational_arrows.server.ENGINE") as engine:
            engine.analyze_moves.return_value = {
                "stale": False,
                "depth": 2,
                "complete": True,
                "legalMoveCount": 2,
                "moves": [],
                "nodes": 720,
                "nps": 12000,
                "elapsedMs": 60,
                "stopReason": "depth_reached",
                "warning": None,
            }
            result = analyze_payload({"fen": START, "from": "e2", "depth": 2})

        self.assertEqual(result["nodes"], 720)
        self.assertEqual(result["nps"], 12000)
        self.assertEqual(result["elapsedMs"], 60)
        self.assertEqual(result["stopReason"], "depth_reached")

    def test_selected_piece_only_returns_legal_moves_for_side_to_move(self):
        _pos, moves = legal_moves_for_square(START, "e2")
        self.assertEqual({move_to_uci(move) for move in moves}, {"e2e3", "e2e4"})

    def test_wrong_side_piece_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "side to move"):
            legal_moves_for_square(START, "e7")

    def test_empty_square_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "No piece"):
            legal_moves_for_square(START, "e4")

    def test_score_bands_do_not_call_every_alternative_bad(self):
        candidates = [
            {"uci": "a2a3", "score": {"kind": "cp", "value": 30}},
            {"uci": "a2a4", "score": {"kind": "cp", "value": 0}},
            {"uci": "b2b3", "score": {"kind": "cp", "value": -80}},
            {"uci": "b2b4", "score": {"kind": "cp", "value": -220}},
        ]
        ordered = classify_candidates(candidates)
        self.assertEqual([item["color"] for item in ordered], ["green", "blue", "yellow", "red"])
        self.assertEqual(ordered[1]["gapCp"], 30)

    def test_positive_and_negative_mate_scores_are_labelled_from_side_to_move(self):
        positive = score_text({"kind": "mate", "value": 2})
        negative = score_text({"kind": "mate", "value": -3})
        self.assertIn("لصالح صاحب الدور", positive)
        self.assertIn("ضد صاحب الدور", negative)
        self.assertNotIn("لصالحك", positive)
        self.assertNotIn("ضدك", negative)
        self.assertIn("غير حاسمة", score_text({"kind": "mate", "value": 0}))
        self.assertNotIn("مات ضدك الآن", score_text({"kind": "mate", "value": 0}))
        self.assertIn("غير حاسمة", best_move_score_text({"kind": "mate", "value": 0}))

    def test_mate_zero_cannot_be_ranked_as_a_loss_or_a_win(self):
        candidates = [
            {"uci": "a2a3", "score": {"kind": "mate", "value": 0}},
            {"uci": "a2a4", "score": {"kind": "cp", "value": 25}},
        ]
        with self.assertRaisesRegex(ValueError, "Ambiguous mate score 0"):
            classify_candidates(candidates)

    def test_mate_wins_are_ordered_by_mate_distance_not_centipawns(self):
        candidates = [
            {"uci": "a2a3", "score": {"kind": "cp", "value": 500}},
            {"uci": "a2a4", "score": {"kind": "mate", "value": 4}},
            {"uci": "b2b3", "score": {"kind": "mate", "value": 1}},
            {"uci": "b2b4", "score": {"kind": "mate", "value": -3}},
        ]
        ordered = classify_candidates(candidates)
        self.assertEqual([item["uci"] for item in ordered], ["b2b3", "a2a4", "a2a3", "b2b4"])
        self.assertEqual(ordered[1]["gapMate"], 3)
        self.assertIn("لصالح صاحب الدور", ordered[1]["relativeText"])
        self.assertNotIn("لصالحك", ordered[1]["relativeText"])
        self.assertIsNone(ordered[1]["gapCp"])
        self.assertIsNone(ordered[2]["gapCp"])
        self.assertIn("لا يثبت المات", ordered[2]["relativeText"])
        self.assertIn("ماتًا لصالح صاحب الدور", ordered[2]["relativeText"])
        self.assertNotIn("لصالحك", ordered[2]["relativeText"])
        self.assertEqual(ordered[3]["color"], "red")

    def test_mate_loss_lines_prefer_longer_resistance_without_cp_gap(self):
        candidates = [
            {"uci": "a2a3", "score": {"kind": "mate", "value": -2}},
            {"uci": "a2a4", "score": {"kind": "mate", "value": -8}},
        ]
        ordered = classify_candidates(candidates)
        self.assertEqual([item["uci"] for item in ordered], ["a2a4", "a2a3"])
        self.assertEqual(ordered[1]["gapMate"], 6)
        self.assertIsNone(ordered[1]["gapCp"])
        self.assertIn("قبل أفضل خط مقاومة", ordered[1]["relativeText"])
        self.assertIn("ضد صاحب الدور", ordered[1]["relativeText"])
        self.assertNotIn("ضدك", ordered[1]["relativeText"])

    def test_mate_loss_against_side_to_move_is_not_labelled_against_viewer(self):
        candidates = [
            {"uci": "a2a3", "score": {"kind": "cp", "value": 100}},
            {"uci": "a2a4", "score": {"kind": "mate", "value": -2}},
        ]
        ordered = classify_candidates(candidates)
        self.assertEqual(ordered[0]["uci"], "a2a3")
        self.assertEqual(ordered[1]["relativeLabel"], "مات ضد صاحب الدور")
        self.assertIn("ضد صاحب الدور", ordered[1]["relativeText"])
        self.assertNotIn("ضدك", ordered[1]["relativeText"])

    def test_uci_info_string_is_not_parsed_as_analysis(self):
        self.assertIsNone(parse_info_line("info string score cp 25 pv e2e4"))

    def test_uci_info_line_is_parsed_with_pv_and_multipv(self):
        parsed = parse_info_line(
            "info depth 4 multipv 2 score cp -32 "
            "nodes 100 nps 2500 time 40 pv e2e4 e7e5"
        )
        self.assertEqual(parsed["depth"], 4)
        self.assertEqual(parsed["multipv"], 2)
        self.assertEqual(parsed["score"], {"kind": "cp", "value": -32})
        self.assertEqual(parsed["nodes"], 100)
        self.assertEqual(parsed["nps"], 2500)
        self.assertEqual(parsed["engineTimeMs"], 40)
        self.assertEqual(parsed["pv"], ["e2e4", "e7e5"])

    def test_selected_piece_analysis_rejects_illegal_later_pv_move(self):
        position, moves = legal_moves_for_square(START, "e2")
        info = {
            "depth": 2,
            "multipv": 1,
            "score": {"kind": "cp", "value": 12},
            "pv": ["e2e4", "e7e5", "e4e6"],
        }
        bridge = EngineBridge()

        def completed_search(*args, **kwargs):
            return args[4], {1: info}, "e2e4"

        with patch.object(bridge, "_run_search", side_effect=completed_search):
            result = bridge.analyze_moves(START, moves, depth=2)

        self.assertFalse(result["complete"])
        self.assertEqual(result["moves"], [])
        self.assertEqual(result["bestmove"], "e2e4")
        self.assertIn("جزئية", result["warning"])

    def test_best_move_analysis_is_unrestricted_single_pv_and_keeps_info(self):
        bridge = EngineBridge()
        info = {"depth": 2, "multipv": 1, "score": {"kind": "cp", "value": 24},
                "pv": ["e2e4", "e7e5"]}
        with patch.object(bridge, "_run_search", return_value=(1, {1: info}, "e2e4")) as run:
            result = bridge.best_move_analysis(START, depth=2)
        self.assertEqual(result["bestmove"], "e2e4")
        self.assertEqual(result["info"], info)
        args, kwargs = run.call_args
        self.assertEqual(args, (START, 2, None, 1, 1))
        self.assertEqual(kwargs, {"history": None, "start_fen": None})

    def test_selected_piece_facts_keep_history_for_fivefold_draw_detection(self):
        history = ["g1f3", "g8f6", "f3g1", "f6g8"] * 3 + ["g1f3", "g8f6", "f3g1"]
        position = Position(START, strict_fen=True)
        for token in history:
            move = uci_to_move(position, token)
            self.assertIsNotNone(move, token)
            position.make_move(move)
        last_move = uci_to_move(position, "f6g8")
        self.assertIsNotNone(last_move)
        info = {
            "depth": 1,
            "multipv": 1,
            "score": {"kind": "cp", "value": 0},
            "pv": ["f6g8"],
        }
        bridge = EngineBridge()

        def completed_search(*args, **kwargs):
            return args[4], {1: info}, "f6g8"

        with patch.object(bridge, "_run_search", side_effect=completed_search):
            result = bridge.analyze_moves(
                position.to_fen(),
                [last_move],
                depth=1,
                history=history,
                start_fen=START,
            )

        self.assertTrue(result["complete"])
        self.assertIn("التكرار الخماسي", result["moves"][0]["reason"])

    def test_selected_piece_analysis_stops_after_fivefold_repetition(self):
        history = ["g1f3", "g8f6", "f3g1", "f6g8"] * 4
        position = Position(START, strict_fen=True)
        for token in history:
            move = uci_to_move(position, token)
            self.assertIsNotNone(move, token)
            position.make_move(move)
        self.assertEqual(position.automatic_draw_status(), "fivefold_repetition")
        with patch("educational_arrows.server.ENGINE") as engine:
            result = analyze_payload({
                "fen": position.to_fen(),
                "from": "g1",
                "startFen": START,
                "history": history,
                "depth": 2,
            })
        engine.analyze_moves.assert_not_called()
        self.assertEqual(result["terminal"], "fivefold_repetition")
        self.assertIn("التكرار الخماسي", result["terminalText"])
        self.assertEqual(result["moves"], [])
        self.assertEqual(result["depth"], 0)
        self.assertTrue(result["complete"])

    def test_selected_piece_analysis_stops_after_seventyfive_move_draw(self):
        fen = "4k3/8/8/8/8/8/8/R3K3 w - - 150 75"
        position = Position(fen, strict_fen=True)
        self.assertEqual(position.automatic_draw_status(), "seventyfive_moves")
        with patch("educational_arrows.server.ENGINE") as engine:
            result = analyze_payload({"fen": fen, "from": "a1", "depth": 2})
        engine.analyze_moves.assert_not_called()
        self.assertEqual(result["terminal"], "seventyfive_moves")
        self.assertIn("الخمس والسبعين نقلة", result["terminalText"])
        self.assertEqual(result["moves"], [])

    def test_best_move_payload_returns_matching_legal_move_score_and_pv(self):
        info = {"depth": 2, "multipv": 1, "score": {"kind": "cp", "value": 24},
                "pv": ["e2e4", "e7e5"]}
        with patch("educational_arrows.server.ENGINE") as engine:
            engine.best_move_analysis.return_value = {
                "bestmove": "e2e4",
                "info": info,
                "nodes": 321,
                "nps": 4567,
                "elapsedMs": 18,
                "stopReason": "depth_reached",
            }
            result = best_move_payload({"fen": START, "depth": 2})
        self.assertEqual(result["uci"], "e2e4")
        self.assertEqual((result["from"], result["to"]), ("e2", "e4"))
        self.assertEqual(result["score"], {"kind": "cp", "value": 24})
        self.assertEqual(result["pv"], ["e2e4", "e7e5"])
        self.assertEqual(result["depth"], 2)
        self.assertEqual(result["nodes"], 321)
        self.assertEqual(result["nps"], 4567)
        self.assertEqual(result["elapsedMs"], 18)
        self.assertEqual(result["stopReason"], "depth_reached")
        self.assertEqual(result["source"], "PyChess UCI")
        args, kwargs = engine.best_move_analysis.call_args
        self.assertEqual(args, (START,))
        self.assertEqual(kwargs, {
            "depth": 2, "client_id": None, "request_id": None,
            "history": None, "start_fen": START, "multipv": 2,
        })

    def test_best_move_payload_accepts_verified_syzygy_depth_zero_line(self):
        single_move_fen = "k7/8/2K5/Q7/8/8/8/8 b - - 0 1"
        pos = Position(single_move_fen, strict_fen=True)
        legal_uci = [move_to_uci(move) for move in pos.legal_moves()]
        self.assertEqual(legal_uci, ["a8b8"])
        self.assertIsNotNone(uci_to_move(pos, "a8b8"))
        info = {
            "depth": 0, "multipv": 1,
            "score": {"kind": "cp", "value": -25},
            "pv": ["a8b8"],
            "source": "syzygy_root",
        }
        with patch("educational_arrows.server.ENGINE") as engine:
            engine.best_move_analysis.return_value = {
                "bestmove": "a8b8", "info": info,
            }
            result = best_move_payload({"fen": single_move_fen, "depth": 4})
        self.assertEqual(engine.best_move_analysis.call_args.kwargs["multipv"], 1)
        self.assertEqual(result["uci"], "a8b8")
        self.assertEqual(result["source"], "Syzygy tablebase")
        self.assertEqual(result["depth"], 0)
        self.assertEqual(result["score"], {"kind": "cp", "value": -25})
        self.assertEqual(result["pv"], ["a8b8"])
        self.assertFalse(result["depthReached"])
        # An explicitly verified Syzygy root result is complete without iterative deepening.
        self.assertIsNone(result["warning"])

    def test_best_move_payload_rejects_boolean_actual_depth(self):
        with patch("educational_arrows.server.ENGINE") as engine:
            engine.best_move_analysis.return_value = {
                "bestmove": "e2e4",
                "info": {
                    "depth": True,
                    "multipv": 1,
                    "score": {"kind": "cp", "value": 24},
                    "pv": ["e2e4"],
                },
            }
            result = best_move_payload({"fen": START, "depth": 1})
        self.assertIsNone(result["score"])
        self.assertEqual(result["depth"], 0)
        self.assertEqual(result["pv"], [])
        self.assertTrue(result["warning"])

    def test_best_move_payload_uses_real_uci_engine_and_two_line_comparison(self):
        result = best_move_payload({"fen": START, "depth": 2})
        legal = {
            move_to_uci(move)
            for move in Position(START, strict_fen=True).legal_moves()
        }
        self.assertIn(result["uci"], legal)
        comparison = result["comparison"]
        self.assertTrue(comparison["available"], result)
        self.assertEqual(comparison["method"], "MultiPV")
        self.assertEqual(comparison["status"], "complete")
        self.assertEqual(comparison["depth"], result["depth"])
        self.assertEqual(comparison["alternative"]["rank"], 2)
        self.assertEqual(comparison["alternative"]["depth"], result["depth"])

    def test_best_move_payload_finds_forced_mate_in_one_with_real_uci_engine(self):
        mate_fen = "7k/6pp/5KQ1/8/8/8/8/8 w - - 0 1"
        result = best_move_payload({"fen": mate_fen, "depth": 2})

        self.assertEqual(result["uci"], "g6g7", result)
        self.assertEqual(result["score"], {"kind": "mate", "value": 1}, result)
        self.assertTrue(result["pv"])
        self.assertEqual(result["pv"][0], "g6g7")
        self.assertTrue(result["explanation"]["reasons"])
        self.assertTrue(any(
            "كش مات" in item["text"]
            for item in result["explanation"]["reasons"]
        ))

    def test_best_move_mate_text_uses_side_to_move_not_user_pronouns(self):
        self.assertIn("صاحب الدور", best_move_score_text({"kind": "mate", "value": 2}))
        self.assertIn("صاحب الدور", best_move_score_text({"kind": "mate", "value": -3}))
        self.assertNotIn("لصالحك", best_move_score_text({"kind": "mate", "value": 2}))

    def test_best_move_payload_supports_black_to_move(self):
        with patch("educational_arrows.server.ENGINE") as engine:
            engine.best_move_analysis.return_value = {
                "bestmove": "e7e5",
                "info": {"depth": 1, "score": {"kind": "cp", "value": 10}, "pv": ["e7e5"]},
            }
            result = best_move_payload({"fen": BLACK_TO_MOVE, "depth": 1})
        self.assertEqual(result["uci"], "e7e5")
        self.assertEqual(result["from"], "e7")
        self.assertEqual(result["to"], "e5")

    def test_best_move_payload_supports_promotion_and_reports_the_fact(self):
        with patch("educational_arrows.server.ENGINE") as engine:
            engine.best_move_analysis.return_value = {
                "bestmove": "a7a8q",
                "info": {"depth": 1, "score": {"kind": "cp", "value": 800},
                         "pv": ["a7a8q"]},
            }
            result = best_move_payload({"fen": PROMOTION, "depth": 1})
        self.assertEqual(result["promotion"], "q")
        self.assertIn("ترقية البيدق", result["reason"])
        self.assertEqual(result["pv"], ["a7a8q"])

    def test_best_move_payload_does_not_search_terminal_positions(self):
        for fen, expected in ((CHECKMATE, "checkmate"), (STALEMATE, "stalemate")):
            with self.subTest(status=expected):
                with patch("educational_arrows.server.ENGINE") as engine:
                    result = best_move_payload({"fen": fen, "depth": 2})
                    engine.best_move_analysis.assert_not_called()
                self.assertEqual(result["terminal"], expected)
                self.assertIsNone(result["uci"])
                self.assertEqual(result["pv"], [])

    def test_best_move_payload_rejects_illegal_engine_move(self):
        with patch("educational_arrows.server.ENGINE") as engine:
            engine.best_move_analysis.return_value = {"bestmove": "e2e5", "info": None}
            with self.assertRaisesRegex(RuntimeError, "not legal"):
                best_move_payload({"fen": START, "depth": 1})

    def test_best_move_payload_hides_mismatched_score_and_pv(self):
        with patch("educational_arrows.server.ENGINE") as engine:
            engine.best_move_analysis.return_value = {
                "bestmove": "e2e4",
                "info": {"depth": 2, "score": {"kind": "cp", "value": 50},
                         "pv": ["d2d4"]},
            }
            result = best_move_payload({"fen": START, "depth": 2})
        self.assertTrue(result["noRecommendation"])
        self.assertIsNone(result["bestMove"])
        self.assertIsNone(result["uci"])
        self.assertIsNone(result["from"])
        self.assertIsNone(result["to"])
        self.assertIsNone(result["score"])
        self.assertEqual(result["pv"], [])
        self.assertTrue(result["warning"])

    def test_best_move_payload_rejects_a_partially_illegal_pv(self):
        with patch("educational_arrows.server.ENGINE") as engine:
            engine.best_move_analysis.return_value = {
                "bestmove": "e2e4",
                "info": {"depth": 2, "score": {"kind": "cp", "value": 50},
                         "pv": ["e2e4", "e7e3"]},
            }
            result = best_move_payload({"fen": START, "depth": 2})
        self.assertIsNone(result["score"])
        self.assertEqual(result["pv"], [])

    def test_best_move_payload_rejects_pv_continuation_after_fivefold_draw_and_hides_fallback(self):
        history = ["g1f3", "g8f6", "f3g1", "f6g8"] * 3
        position = Position(START, strict_fen=True)
        for token in history:
            move = uci_to_move(position, token)
            self.assertIsNotNone(move, token)
            position.make_move(move)
        response = {
            "bestmove": "g1f3",
            "info": {
                "depth": 4,
                "multipv": 1,
                "score": {"kind": "cp", "value": 12},
                "pv": ["g1f3", "g8f6", "f3g1", "f6g8", "g1f3"],
            },
        }
        payload = {
            "fen": position.to_fen(),
            "startFen": START,
            "history": history,
            "depth": 4,
        }
        with patch("educational_arrows.server.ENGINE") as engine:
            engine.best_move_analysis.return_value = response
            result = best_move_payload(payload)
        self.assertTrue(result["noRecommendation"])
        self.assertEqual(result["decision"], "insufficient_search_evidence")
        self.assertIsNone(result["uci"])
        self.assertIsNone(result["score"])
        self.assertEqual(result["pv"], [])
        self.assertTrue(result["claimOptions"])
        self.assertIsNotNone(result["warning"])

    def test_best_move_payload_hides_ambiguous_mate_zero_score_and_pv(self):
        with patch("educational_arrows.server.ENGINE") as engine:
            engine.best_move_analysis.return_value = {
                "bestmove": "e2e4",
                "info": {
                    "depth": 2,
                    "score": {"kind": "mate", "value": 0},
                    "pv": ["e2e4"],
                },
            }
            result = best_move_payload({"fen": START, "depth": 2})

        self.assertTrue(result["noRecommendation"])
        self.assertIsNone(result["bestMove"])
        self.assertIsNone(result["uci"])
        self.assertIsNone(result["from"])
        self.assertIsNone(result["to"])
        self.assertIsNone(result["score"])
        self.assertIsNone(result["scoreText"])
        self.assertEqual(result["pv"], [])
        self.assertIn("mate=0", result["warning"])
        self.assertIsNone(result["explanation"])

    def test_selected_piece_analysis_suppresses_multi_pv_classification_for_mate_zero(self):
        _position, moves = legal_moves_for_square(START, "e2")
        first = move_to_uci(moves[0])
        second = move_to_uci(moves[1])
        infos = {
            1: {
                "depth": 2, "multipv": 1,
                "score": {"kind": "mate", "value": 0},
                "pv": [first],
            },
            2: {
                "depth": 2, "multipv": 2,
                "score": {"kind": "cp", "value": 15},
                "pv": [second],
            },
        }
        bridge = EngineBridge()
        with patch.object(bridge, "_run_search", return_value=(1, infos, first)):
            result = bridge.analyze_moves(START, moves, 2)

        self.assertFalse(result["complete"])
        self.assertEqual(result["moves"], [])
        self.assertIn("mate=0", result["warning"])


    def test_new_generation_invalidates_old_search_result(self):
        bridge = EngineBridge()
        older = bridge._begin_request()
        newer = bridge._begin_request()
        self.assertFalse(bridge.token_is_current(older))
        self.assertTrue(bridge.token_is_current(newer))


    def test_arabic_explanation_reports_an_immediate_recapture_option_for_the_knight(self):
        fen = "4r2k/8/8/8/4N3/8/8/3Q3K w - - 0 1"
        position = Position(fen, strict_fen=True)
        move = uci_to_move(position, "d1e2")
        self.assertIsNotNone(move)

        explanation = build_move_explanation(
            position, move, pv=["d1e2"], depth=2
        )

        protected = [
            item for item in explanation["reasons"]
            if item["code"] == "piece_defended"
        ]
        self.assertTrue(protected)
        self.assertIn("الحصان", protected[0]["text"])
        self.assertIn("قابلاً لرد قانوني مباشر", protected[0]["text"])
        self.assertIn("يتيح أخذ القطعة المهاجمة", protected[0]["text"])
        self.assertIn("لا يثبت أن التبادل رابح", protected[0]["text"])
        self.assertNotIn("تحمي الحصان", protected[0]["text"])
        self.assertNotIn("كسبًا مجانيًا", protected[0]["text"])

    def test_recapture_possibility_does_not_claim_the_exchange_is_profitable(self):
        # After Qe2, either the rook or bishop can take the knight on e4 and
        # the queen has an immediate recapture. The bishop can then recapture
        # that queen, so the first recapture alone does not settle the exchange.
        position = Position(
            "4r2k/8/2b5/8/4N3/8/8/3Q3K w - - 0 1",
            strict_fen=True,
        )
        move = uci_to_move(position, "d1e2")
        self.assertIsNotNone(move)

        explanation = build_move_explanation(position, move, depth=2)
        reasons = [
            item for item in explanation["reasons"]
            if item["code"] == "piece_defended"
        ]
        self.assertTrue(reasons)
        self.assertIn("لا يثبت أن التبادل رابح", reasons[0]["text"])
        self.assertNotIn("تربح التبادل", reasons[0]["text"])

    def test_giving_check_does_not_claim_another_piece_is_permanently_saved(self):
        position = Position(
            "r7/7k/8/8/6N1/8/8/Q3K3 w - - 0 1",
            strict_fen=True,
        )
        move = uci_to_move(position, "g4f6")
        self.assertIsNotNone(move)
        after = clone_position(position)
        after.make_move(move)
        self.assertTrue(after.in_check())
        reasons = _protection_reasons(position, move, after)
        self.assertEqual(reasons, [])

    def test_pinned_enemy_rook_is_not_reported_as_a_legal_attacker(self):
        position = Position(
            "k7/8/8/8/rQ6/8/8/R6K w - - 0 1",
            strict_fen=True,
        )
        profiles = _capture_profiles(position, "b")
        self.assertNotIn("b4", profiles)

    def test_explanation_note_does_not_claim_a_missing_main_line(self):
        position = Position(START, strict_fen=True)
        move = uci_to_move(position, "e2e4")
        self.assertIsNotNone(move)
        explanation = build_move_explanation(position, move, pv=[], depth=0)
        self.assertIsNone(explanation["line"])
        self.assertNotIn("الخط الرئيسي", explanation["note"])
        self.assertIn("لم يتوفر خط رئيسي موثوق", explanation["note"])

    def test_black_piece_defended_reason_is_emitted_for_a_legal_recapture(self):
        position = Position(
            "k3q3/8/8/3n4/8/8/8/K2R4 b - - 0 1",
            strict_fen=True,
        )
        move = uci_to_move(position, "e8d7")
        self.assertIsNotNone(move)
        explanation = build_move_explanation(position, move, pv=["e8d7"], depth=2)
        protected = [
            item for item in explanation["reasons"]
            if item["code"] == "piece_defended"
        ]
        self.assertTrue(protected)
        self.assertIn("لا يثبت أن التبادل رابح", protected[0]["text"])

    def test_black_piece_saved_reason_is_emitted_for_a_real_legal_escape(self):
        position = Position(
            "3k3q/8/8/8/8/8/8/3K3R b - - 0 1",
            strict_fen=True,
        )
        move = uci_to_move(position, "h8g8")
        self.assertIsNotNone(move)
        after = clone_position(position)
        after.make_move(move)
        reasons = _protection_reasons(position, move, after)
        self.assertTrue(any(
            item["code"] == "piece_saved" and item["square"] == "g8"
            for item in reasons
        ))

    def test_black_promotion_is_reported_as_a_move_fact(self):
        position = Position(
            "k7/8/8/8/8/8/7p/K7 b - - 0 1",
            strict_fen=True,
        )
        move = uci_to_move(position, "h2h1q")
        self.assertIsNotNone(move)
        explanation = build_move_explanation(position, move, pv=["h2h1q"], depth=1)
        self.assertTrue(any(
            item["code"] == "promotion" for item in explanation["reasons"]
        ))

    def test_black_checkmate_and_mate_evaluation_are_explained(self):
        position = Position(
            "8/8/8/8/8/5k2/5q2/7K b - - 0 1",
            strict_fen=True,
        )
        move = uci_to_move(position, "f2g2")
        self.assertIsNotNone(move)
        explanation = build_move_explanation(
            position, move, pv=["f2g2"],
            score={"kind": "mate", "value": 1}, depth=2,
        )
        codes = {item["code"] for item in explanation["reasons"]}
        self.assertIn("checkmate", codes)
        self.assertIn("mate_evaluation", codes)

    def test_piece_saved_reason_is_emitted_for_a_real_legal_escape(self):
        position = Position(
            "r3k3/8/8/8/8/8/8/Q3K3 w - - 0 1",
            strict_fen=True,
        )
        move = uci_to_move(position, "a1b1")
        self.assertIsNotNone(move)
        after = clone_position(position)
        after.make_move(move)
        reasons = _protection_reasons(position, move, after)
        self.assertTrue(any(
            item["code"] == "piece_saved" and item["square"] == "b1"
            for item in reasons
        ))

    def test_arabic_explanation_does_not_invent_a_tactical_reason(self):
        position = Position(START, strict_fen=True)
        move = uci_to_move(position, "e2e4")
        self.assertIsNotNone(move)

        explanation = build_move_explanation(position, move, pv=["e2e4", "e7e5"], depth=3)

        self.assertEqual(explanation["reasons"], [])
        self.assertIn("لم تكشف الحسابات التكتيكية", explanation["fallback"])
        self.assertIn("الأبيض:", explanation["line"])
        self.assertIn("الأسود:", explanation["line"])


    def test_en_passant_is_attributed_to_the_captured_pawn_square_for_both_sides(self):
        white_ep = Position(
            "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1",
            strict_fen=True,
        )
        white_profiles = _capture_profiles(white_ep, "w")
        self.assertTrue(any(item["victim"] == "p" for item in white_profiles["d5"]))

        black_ep = Position(
            "4k3/8/8/8/3Pp3/8/8/4K3 b - d3 0 1",
            strict_fen=True,
        )
        black_profiles = _capture_profiles(black_ep, "b")
        self.assertTrue(any(item["victim"] == "P" for item in black_profiles["d4"]))

    def test_server_move_facts_names_both_en_passant_squares_for_both_sides(self):
        white = Position(
            "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1",
            strict_fen=True,
        )
        white_before = white.to_fen()
        white_move = uci_to_move(white, "e5d6")
        self.assertIsNotNone(white_move)
        white_facts = move_facts(white, white_move)
        self.assertIn("بالتجاوز من d5 إلى d6", white_facts)
        self.assertIn("بيدق", white_facts)
        self.assertEqual(white.to_fen(), white_before)

        black = Position(
            "4k3/8/8/8/3Pp3/8/8/4K3 b - d3 0 1",
            strict_fen=True,
        )
        black_before = black.to_fen()
        black_move = uci_to_move(black, "e4d3")
        self.assertIsNotNone(black_move)
        black_facts = move_facts(black, black_move)
        self.assertIn("بالتجاوز من d4 إلى d3", black_facts)
        self.assertIn("بيدق", black_facts)
        self.assertEqual(black.to_fen(), black_before)


    def test_hypothetical_opponent_probe_expires_current_en_passant_right(self):
        position = Position(
            "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1",
            strict_fen=True,
        )
        probe = _position_with_turn(position, "b")
        self.assertEqual(probe.to_fen().split()[3], "-")

    def test_explanation_does_not_turn_mate_zero_into_a_winner_claim(self):
        position = Position(START, strict_fen=True)
        move = uci_to_move(position, "e2e4")
        self.assertIsNotNone(move)

        explanation = build_move_explanation(
            position,
            move,
            pv=["e2e4"],
            score={"kind": "mate", "value": 0},
            depth=2,
        )

        self.assertIn("غير حاسمة", explanation["scoreWarning"])
        self.assertFalse(any(
            item["code"] == "mate_evaluation"
            for item in explanation["reasons"]
        ))
        self.assertNotIn("مات ضد صاحب الدور الآن", " ".join(
            item["text"] for item in explanation["reasons"]
        ))


    def test_arabic_explanation_reports_a_direct_capture_as_a_fact(self):
        fen = "4k3/8/8/3p4/4P3/8/8/4K3 w - - 0 1"
        position = Position(fen, strict_fen=True)
        move = uci_to_move(position, "e4d5")
        self.assertIsNotNone(move)

        explanation = build_move_explanation(position, move, pv=["e4d5"], depth=1)

        self.assertTrue(any(item["code"] == "capture" for item in explanation["reasons"]))
        self.assertTrue(any("البيدق" in item["text"] for item in explanation["reasons"]))


    def test_white_en_passant_explanation_names_captured_and_landing_squares(self):
        position = Position(
            "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1",
            strict_fen=True,
        )
        before = position.to_fen()
        move = uci_to_move(position, "e5d6")
        self.assertIsNotNone(move)

        explanation = build_move_explanation(
            position, move, pv=["e5d6"], depth=2
        )
        capture = next(
            item for item in explanation["reasons"] if item["code"] == "capture"
        )

        self.assertIn("بالتجاوز من d5 إلى d6", explanation["description"])
        self.assertIn("من المربع d5", capture["text"])
        self.assertIn("تهبط على المربع d6", capture["text"])
        self.assertIn("الأبيض:", explanation["line"])
        self.assertEqual(position.to_fen(), before)

    def test_automatic_draw_does_not_masquerade_as_a_piece_becoming_defended(self):
        position = Position(
            "1r2k3/8/8/8/8/8/8/1N2K2R w - - 149 75",
            strict_fen=True,
        )
        before = _capture_profiles(position, "b")
        self.assertTrue(any(
            item["victim"] == "N" and not item["recapturable"]
            for item in before["b1"]
        ))
        move = uci_to_move(position, "h1h2")
        self.assertIsNotNone(move)
        after = clone_position(position)
        after.make_move(move)
        self.assertEqual(after.automatic_draw_status(), "seventyfive_moves")
        reasons = _protection_reasons(position, move, after)
        self.assertEqual(reasons, [])

    def test_builder_rejects_move_from_fivefold_finished_root(self):
        position = Position(START, strict_fen=True)
        cycle = ["g1f3", "g8f6", "f3g1", "f6g8"]
        for _ in range(4):
            for token in cycle:
                move = uci_to_move(position, token)
                self.assertIsNotNone(move, token)
                position.make_move(move)
        self.assertTrue(position.automatic_draw_status())
        still_legal = uci_to_move(position, "g1f3")
        self.assertIsNotNone(still_legal)
        with self.assertRaisesRegex(ValueError, "automatically finished"):
            build_move_explanation(position, still_legal)

    def test_builder_rejects_illegal_move_in_supplied_position(self):
        position = Position(START, strict_fen=True)
        illegal_move = (52, 28, None)  # e2-e5 is not legal in the initial position.
        with self.assertRaisesRegex(ValueError, "legal move"):
            build_move_explanation(position, illegal_move)

    def test_builder_hides_pv_that_does_not_start_with_the_selected_move(self):
        position = Position(START, strict_fen=True)
        move = uci_to_move(position, "e2e4")
        explanation = build_move_explanation(
            position, move, pv=["d2d4", "d7d5"], depth=2
        )
        self.assertIsNone(explanation["line"])

    def test_builder_hides_pv_that_continues_after_fivefold_repetition(self):
        position = Position(START, strict_fen=True)
        cycle = ["g1f3", "g8f6", "f3g1", "f6g8"]
        for _ in range(3):
            for token in cycle:
                move = uci_to_move(position, token)
                self.assertIsNotNone(move, token)
                position.make_move(move)
        selected = uci_to_move(position, "g1f3")
        pv = cycle + ["g1f3"]
        explanation = build_move_explanation(position, selected, pv=pv, depth=4)
        self.assertIsNone(explanation["line"])

    def test_move_causing_fivefold_repetition_is_identified_as_automatic_draw(self):
        position = Position(START, strict_fen=True)
        cycle = ["g1f3", "g8f6", "f3g1", "f6g8"]
        for _ in range(3):
            for token in cycle:
                move = uci_to_move(position, token)
                self.assertIsNotNone(move, token)
                position.make_move(move)
        for token in cycle[:3]:
            move = uci_to_move(position, token)
            self.assertIsNotNone(move, token)
            position.make_move(move)
        final_move = uci_to_move(position, "f6g8")
        self.assertIsNotNone(final_move)
        explanation = build_move_explanation(position, final_move, pv=["f6g8"], depth=1)
        self.assertIn("automatic_draw", [item["code"] for item in explanation["reasons"]])
        self.assertIn("التكرار الخماسي", explanation["description"])

    def test_move_causing_seventyfive_move_draw_is_identified(self):
        position = Position("4k3/8/8/8/8/8/8/R3K3 w - - 149 75", strict_fen=True)
        move = uci_to_move(position, "a1a8")
        self.assertIsNotNone(move)
        explanation = build_move_explanation(position, move, pv=["a1a8"], depth=1)
        reason_codes = [item["code"] for item in explanation["reasons"]]
        self.assertIn("check", reason_codes)
        self.assertIn("automatic_draw", reason_codes)
        self.assertIn("مع إعطاء كش", explanation["description"])
        self.assertIn("الخمس والسبعين نقلة", explanation["description"])

    def test_builder_hides_entire_pv_when_a_later_ply_is_illegal(self):
        position = Position(START, strict_fen=True)
        move = uci_to_move(position, "e2e4")
        explanation = build_move_explanation(
            position, move, pv=["e2e4", "e7e5", "e4e6"], depth=2
        )
        self.assertIsNone(explanation["line"])

    def test_black_en_passant_explanation_names_captured_and_landing_squares(self):
        position = Position(
            "4k3/8/8/8/3Pp3/8/8/4K3 b - d3 0 1",
            strict_fen=True,
        )
        before = position.to_fen()
        move = uci_to_move(position, "e4d3")
        self.assertIsNotNone(move)

        explanation = build_move_explanation(
            position, move, pv=["e4d3"], depth=2
        )
        capture = next(
            item for item in explanation["reasons"] if item["code"] == "capture"
        )

        self.assertIn("بالتجاوز من d4 إلى d3", explanation["description"])
        self.assertIn("من المربع d4", capture["text"])
        self.assertIn("تهبط على المربع d3", capture["text"])
        self.assertIn("الأسود:", explanation["line"])
        self.assertEqual(position.to_fen(), before)




    def test_best_move_analysis_returns_requested_complete_multipv_lines(self):
        bridge = EngineBridge()
        infos = {
            1: {"depth": 2, "multipv": 1, "score": {"kind": "cp", "value": 24},
                "pv": ["e2e4", "e7e5"]},
            2: {"depth": 2, "multipv": 2, "score": {"kind": "cp", "value": 10},
                "pv": ["d2d4", "d7d5"]},
        }
        with patch.object(bridge, "_run_search", return_value=(1, infos, "e2e4")) as run:
            result = bridge.best_move_analysis(START, depth=2, multipv=2)

        self.assertEqual(result["bestmove"], "e2e4")
        self.assertEqual(result["infos"], infos)
        self.assertEqual(result["multipv"], 2)
        self.assertEqual(run.call_args.args, (START, 2, None, 2, 1))

    def test_best_move_analysis_rejects_unbounded_multipv_request(self):
        bridge = EngineBridge()
        for value in (0, 3, True, "2"):
            with self.subTest(multipv=value):
                with self.assertRaisesRegex(ValueError, "multipv must be an integer"):
                    bridge.best_move_analysis(START, depth=2, multipv=value)

    def test_best_move_payload_compares_verified_same_depth_runner_up(self):
        infos = {
            1: {
                "depth": 2, "multipv": 1,
                "score": {"kind": "cp", "value": 24},
                "pv": ["e2e4", "e7e5"],
            },
            2: {
                "depth": 2, "multipv": 2,
                "score": {"kind": "cp", "value": 10},
                "pv": ["d2d4", "d7d5"],
            },
        }
        with patch("educational_arrows.server.ENGINE") as engine:
            engine.best_move_analysis.return_value = {
                "bestmove": "e2e4",
                "info": infos[1],
                "infos": infos,
                "multipv": 2,
            }
            result = best_move_payload({"fen": START, "depth": 2})

        comparison = result["comparison"]
        self.assertTrue(comparison["available"])
        self.assertEqual(comparison["method"], "MultiPV")
        self.assertEqual(comparison["depth"], 2)
        self.assertEqual(comparison["alternative"]["uci"], "d2d4")
        self.assertEqual(comparison["alternative"]["reply"], "d7d5")
        self.assertEqual(comparison["alternative"]["pv"], ["d2d4", "d7d5"])
        self.assertEqual(comparison["difference"]["kind"], "cp")
        self.assertEqual(comparison["difference"]["value"], 14)
        self.assertIn("0.14 بيدق", comparison["difference"]["text"])
        self.assertIn("لا يثبت وحده سبباً تكتيكياً", comparison["note"])
        self.assertEqual(engine.best_move_analysis.call_args.kwargs["multipv"], 2)

    def test_best_move_payload_hides_comparison_when_runner_up_pv_is_illegal(self):
        infos = {
            1: {
                "depth": 2, "multipv": 1,
                "score": {"kind": "cp", "value": 24},
                "pv": ["e2e4", "e7e5"],
            },
            2: {
                "depth": 2, "multipv": 2,
                "score": {"kind": "cp", "value": 10},
                "pv": ["d2d4", "d7d5", "e2e5"],
            },
        }
        with patch("educational_arrows.server.ENGINE") as engine:
            engine.best_move_analysis.return_value = {
                "bestmove": "e2e4", "info": infos[1], "infos": infos, "multipv": 2,
            }
            result = best_move_payload({"fen": START, "depth": 2})

        self.assertFalse(result["comparison"]["available"])
        self.assertEqual(result["comparison"]["status"], "illegal_line")
        self.assertIn("أُخفيت المقارنة", result["comparison"]["note"])

    def test_best_move_payload_does_not_mix_multipv_depths(self):
        infos = {
            1: {
                "depth": 3, "multipv": 1,
                "score": {"kind": "cp", "value": 24},
                "pv": ["e2e4", "e7e5"],
            },
            2: {
                "depth": 2, "multipv": 2,
                "score": {"kind": "cp", "value": 10},
                "pv": ["d2d4", "d7d5"],
            },
        }
        with patch("educational_arrows.server.ENGINE") as engine:
            engine.best_move_analysis.return_value = {
                "bestmove": "e2e4", "info": infos[1], "infos": infos, "multipv": 2,
            }
            result = best_move_payload({"fen": START, "depth": 3})

        self.assertFalse(result["comparison"]["available"])
        self.assertEqual(result["comparison"]["status"], "depth_mismatch")
        self.assertNotIn("difference", result["comparison"])

    def test_best_move_payload_never_converts_mate_and_cp_into_a_cp_gap(self):
        infos = {
            1: {
                "depth": 2, "multipv": 1,
                "score": {"kind": "cp", "value": 24},
                "pv": ["e2e4", "e7e5"],
            },
            2: {
                "depth": 2, "multipv": 2,
                "score": {"kind": "mate", "value": -5},
                "pv": ["d2d4", "d7d5"],
            },
        }
        with patch("educational_arrows.server.ENGINE") as engine:
            engine.best_move_analysis.return_value = {
                "bestmove": "e2e4", "info": infos[1], "infos": infos, "multipv": 2,
            }
            result = best_move_payload({"fen": START, "depth": 2})

        difference = result["comparison"]["difference"]
        self.assertEqual(difference["kind"], "incomparable")
        self.assertIsNone(difference["value"])
        self.assertIn("لا نحسب فرقاً رقمياً", difference["text"])


    def test_best_move_comparison_compares_two_positive_mate_distances(self):
        pos = Position(START, strict_fen=True)
        infos = {
            1: {
                "depth": 2, "multipv": 1,
                "score": {"kind": "mate", "value": 2},
                "pv": ["e2e4", "e7e5"],
            },
            2: {
                "depth": 2, "multipv": 2,
                "score": {"kind": "mate", "value": 5},
                "pv": ["d2d4", "d7d5"],
            },
        }
        comparison = _build_best_move_comparison(pos, infos, "e2e4", 2, 2)
        self.assertTrue(comparison["available"])
        self.assertEqual(comparison["difference"]["kind"], "mate_distance")
        self.assertEqual(comparison["difference"]["value"], 3)

    def test_best_move_comparison_compares_two_negative_mate_distances(self):
        pos = Position(START, strict_fen=True)
        infos = {
            1: {
                "depth": 2, "multipv": 1,
                "score": {"kind": "mate", "value": -8},
                "pv": ["e2e4", "e7e5"],
            },
            2: {
                "depth": 2, "multipv": 2,
                "score": {"kind": "mate", "value": -4},
                "pv": ["d2d4", "d7d5"],
            },
        }
        comparison = _build_best_move_comparison(pos, infos, "e2e4", 2, 2)
        self.assertTrue(comparison["available"])
        self.assertEqual(comparison["difference"]["kind"], "mate_distance")
        self.assertEqual(comparison["difference"]["value"], 4)

    def test_best_move_comparison_keeps_positive_mate_and_cp_incomparable(self):
        pos = Position(START, strict_fen=True)
        infos = {
            1: {
                "depth": 2, "multipv": 1,
                "score": {"kind": "mate", "value": 3},
                "pv": ["e2e4", "e7e5"],
            },
            2: {
                "depth": 2, "multipv": 2,
                "score": {"kind": "cp", "value": 550},
                "pv": ["d2d4", "d7d5"],
            },
        }
        comparison = _build_best_move_comparison(pos, infos, "e2e4", 2, 2)
        self.assertTrue(comparison["available"])
        self.assertEqual(comparison["difference"]["kind"], "incomparable")
        self.assertIsNone(comparison["difference"]["value"])

    def test_best_move_comparison_rejects_boolean_second_depth_and_rank(self):
        pos = Position(START, strict_fen=True)
        infos = {
            1: {
                "depth": 1, "multipv": 1,
                "score": {"kind": "cp", "value": 20},
                "pv": ["e2e4"],
            },
            2: {
                "depth": True, "multipv": 2,
                "score": {"kind": "cp", "value": 10},
                "pv": ["d2d4"],
            },
        }
        depth_result = _build_best_move_comparison(pos, infos, "e2e4", 2, 2)
        self.assertEqual(depth_result["status"], "depth_mismatch")

        infos[2]["depth"] = 1
        infos[1]["multipv"] = True
        rank_result = _build_best_move_comparison(pos, infos, "e2e4", 2, 2)
        self.assertEqual(rank_result["status"], "rank_mismatch")

    def test_best_move_payload_does_not_label_a_draw_fallback_as_a_recommendation(self):
        fen = "5r1k/8/5n2/8/4K3/2B5/8/8 w - - 99 1"
        with patch("educational_arrows.server.ENGINE") as engine:
            engine.best_move_analysis.return_value = {
                "bestmove": "c3f6",
                "info": {
                    "depth": 2, "multipv": 1,
                    "score": {"kind": "cp", "value": 0},
                    "pv": ["c3f6"],
                },
            }
            result = best_move_payload({"fen": fen, "depth": 2})

        self.assertTrue(result["noRecommendation"])
        self.assertEqual(result["decision"], "draw_claim_available")
        self.assertIsNone(result["uci"])
        self.assertIsNone(result["bestMove"])
        self.assertIsNone(result["score"])
        self.assertEqual(result["pv"], [])
        self.assertTrue(any(
            option["claim"] == "fifty_moves" and option["move"] is not None
            for option in result["claimOptions"]
        ))
        self.assertIn("لم نعرض النقلة الاحتياطية", result["message"])

    def test_real_best_move_endpoint_does_not_publish_a_fallback_when_draw_is_claimable(self):
        fen = "5r1k/8/5n2/8/4K3/2B5/8/8 w - - 99 1"
        result = best_move_payload({"fen": fen, "depth": 2})
        self.assertTrue(result["noRecommendation"], result)
        self.assertIsNone(result["uci"])
        self.assertIsNone(result["score"])
        self.assertEqual(result["decision"], "draw_claim_available")
        self.assertTrue(result["claimOptions"])


    def test_castling_explanations_cover_both_sides_for_both_colours(self):
        cases = (
            (
                "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1",
                "e1g1",
                "الأبيض",
            ),
            (
                "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1",
                "e1c1",
                "الأبيض",
            ),
            (
                "r3k2r/8/8/8/8/8/8/R3K2R b KQkq - 0 1",
                "e8g8",
                "الأسود",
            ),
            (
                "r3k2r/8/8/8/8/8/8/R3K2R b KQkq - 0 1",
                "e8c8",
                "الأسود",
            ),
        )

        for fen, uci, side in cases:
            with self.subTest(move=uci):
                position = Position(fen, strict_fen=True)
                original_fen = position.to_fen()
                move = uci_to_move(position, uci)
                self.assertIsNotNone(move, uci)

                explanation = build_move_explanation(
                    position, move, pv=[uci], depth=1
                )

                castling_reasons = [
                    item for item in explanation["reasons"]
                    if item["code"] == "castling"
                ]
                self.assertEqual(len(castling_reasons), 1)
                self.assertIn("التبييت", castling_reasons[0]["text"])
                self.assertIn(side + ":", explanation["description"])
                self.assertIn("الملك", explanation["description"])
                self.assertEqual(explanation["move"], uci)
                self.assertEqual(position.to_fen(), original_fen)

    def test_ordinary_king_move_is_not_misclassified_as_castling(self):
        position = Position(
            "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1",
            strict_fen=True,
        )
        move = uci_to_move(position, "e1f1")
        self.assertIsNotNone(move)

        explanation = build_move_explanation(position, move, pv=["e1f1"], depth=1)

        self.assertFalse(any(
            item["code"] == "castling"
            for item in explanation["reasons"]
        ))


    def test_opponent_level_full_root_search_does_not_restrict_all_legal_moves(self):
        bridge = EngineBridge()
        info = {
            "depth": 3, "multipv": 1,
            "score": {"kind": "cp", "value": 24},
            "pv": ["e2e4"],
        }
        with patch.object(bridge, "_begin_client_request", return_value=(7, None, False)):
            with patch.object(bridge, "token_is_current", return_value=True):
                with patch.object(
                    bridge, "_run_search", return_value=(7, {1: info}, "e2e4")
                ) as run:
                    result = bridge.best_move_analysis_for_level(START, level=3)

        self.assertEqual(result["move"], "e2e4")
        self.assertTrue(result["multipv_complete"])
        args, kwargs = run.call_args
        self.assertEqual(args, (START, 3, None, 1, 7))
        self.assertEqual(kwargs, {"history": None, "start_fen": None})

    def test_opponent_level_full_root_search_runs_against_real_uci_engine(self):
        bridge = EngineBridge()
        try:
            result = bridge.best_move_analysis_for_level(START, level=3)
        finally:
            bridge.close()

        legal = {
            move_to_uci(move)
            for move in Position(START, strict_fen=True).legal_moves()
        }
        self.assertIn(result["move"], legal)
        self.assertIn(result["bestmove"], legal)
        self.assertTrue(result["multipv_complete"], result)
        self.assertEqual(result["depth"], 3)
        self.assertGreater(result["nodes"], 0)
        self.assertGreater(result["nps"], 0)
        self.assertGreaterEqual(result["elapsedMs"], 0)

    def test_castling_tracks_the_rook_moved_from_h_file_to_f_file(self):
        position = Position(
            "4k2r/8/8/8/8/8/8/4K2R w K - 0 1",
            strict_fen=True,
        )
        move = uci_to_move(position, "e1g1")
        self.assertIsNotNone(move)
        after = clone_position(position)
        after.make_move(move)

        reasons = _protection_reasons(position, move, after)
        rook_reasons = [
            item for item in reasons
            if item["square"] == "f1" and item["piece"] == "R"
        ]
        self.assertTrue(rook_reasons, reasons)
        self.assertEqual(rook_reasons[0]["code"], "piece_saved")
        self.assertIn("التبييت", rook_reasons[0]["text"])
        self.assertIn("القلعة", rook_reasons[0]["text"])

    def test_promotion_tracks_the_promoted_piece_as_the_saved_piece(self):
        position = Position(
            "8/PB6/8/8/7k/8/r7/7K w - - 0 1",
            strict_fen=True,
        )
        move = uci_to_move(position, "a7a8q")
        self.assertIsNotNone(move)
        after = clone_position(position)
        after.make_move(move)

        reasons = _protection_reasons(position, move, after)
        promoted = [
            item for item in reasons
            if item["square"] == "a8" and item["piece"] == "Q"
        ]
        self.assertTrue(promoted, reasons)
        self.assertEqual(promoted[0]["code"], "piece_saved")
        self.assertIn("ترقية البيدق", promoted[0]["text"])
        self.assertIn("الوزير", promoted[0]["text"])

    def test_black_castling_tracks_the_rook_moved_from_h8_to_f8(self):
        position = Position(
            "4k2r/8/8/8/8/8/8/4K2R b k - 0 1",
            strict_fen=True,
        )
        move = uci_to_move(position, "e8g8")
        self.assertIsNotNone(move)
        after = clone_position(position)
        after.make_move(move)

        reasons = _protection_reasons(position, move, after)
        rook_reasons = [
            item for item in reasons
            if item["square"] == "f8" and item["piece"] == "r"
        ]
        self.assertTrue(rook_reasons, reasons)
        self.assertEqual(rook_reasons[0]["code"], "piece_saved")
        self.assertIn("التبييت", rook_reasons[0]["text"])
        self.assertIn("القلعة", rook_reasons[0]["text"])

    def test_black_promotion_tracks_the_promoted_piece_as_the_saved_piece(self):
        position = Position(
            "7k/R7/8/8/7K/8/p7/1R6 b - - 0 1",
            strict_fen=True,
        )
        move = uci_to_move(position, "a2b1q")
        self.assertIsNotNone(move)
        after = clone_position(position)
        after.make_move(move)

        reasons = _protection_reasons(position, move, after)
        promoted = [
            item for item in reasons
            if item["square"] == "b1" and item["piece"] == "q"
        ]
        self.assertTrue(promoted, reasons)
        self.assertEqual(promoted[0]["code"], "piece_saved")
        self.assertIn("ترقية البيدق", promoted[0]["text"])
        self.assertIn("الوزير", promoted[0]["text"])


    def test_play_payload_level_search_preserves_fifty_move_draw_claim(self):
        fen = "5r1k/8/5n2/8/4K3/2B5/8/8 w - - 99 1"
        position = Position(fen, strict_fen=True)
        quiet_legal_moves = [
            move for move in position.legal_moves()
            if position.board[move[0]].upper() != "P"
            and position.board[move[1]] == "."
            and move[2] is None
        ]
        self.assertTrue(quiet_legal_moves)
        human_move = quiet_legal_moves[0]
        human_uci = move_to_uci(human_move)
        position.make_move(human_move)
        self.assertTrue(any(
            option["claim"] == "fifty_moves"
            for option in position.draw_claim_options()
        ))
        legal_black_move = move_to_uci(position.legal_moves()[0])
        analysis = {
            "move": legal_black_move,
            "bestmove": legal_black_move,
            "info": {
                "depth": 3,
                "multipv": 1,
                "score": {"kind": "cp", "value": 0},
                "pv": [legal_black_move],
            },
            "multipv_complete": True,
        }

        with patch.object(
            EngineBridge, "best_move_analysis_for_level", return_value=analysis
        ) as run:
            result = play_payload({
                "fen": fen,
                "move": human_uci,
                "opponentLevel": 3,
            })

        run.assert_called_once()
        self.assertEqual(run.call_args.kwargs["level"], 3)
        self.assertEqual(result["status"], "draw_claimed_by_engine")
        self.assertIsNone(result["engineMove"])
        self.assertIsNotNone(result["drawClaimedByEngine"])
    def test_unrestricted_root_search_probes_and_stores_root_transposition_table(self):
        position = Position(START, strict_fen=True)
        table = TranspositionTable(1)
        with patch.object(table, "probe", wraps=table.probe) as probe:
            with patch.object(table, "store", wraps=table.store) as store:
                searcher = Searcher(
                    position,
                    table,
                    config=SearchConfig(),
                    searchmoves=None,
                )
                best_move, _pv = searcher.search_with_pv(max_depth=2, silent=True)

        self.assertIsNotNone(best_move)
        self.assertTrue(
            any(call.args[4] == 0 for call in probe.call_args_list),
            "Unrestricted search did not probe the root TT entry",
        )
        self.assertTrue(
            any(call.args[5] == 0 for call in store.call_args_list),
            "Unrestricted search did not store a root TT entry",
        )

    @unittest.skipUnless(SYZYGY_AVAILABLE, "python-chess is not installed")
    def test_unrestricted_root_search_enters_real_syzygy_path_when_fixtures_available(self):
        tables = Path(__file__).parent / "data" / "syzygy"
        manager = SyzygyManager(max_pieces=3)
        self.assertTrue(manager.set_path(str(tables)), "Syzygy fixtures could not be opened")
        try:
            fen = "8/8/8/8/8/4k3/8/4KQ2 w - - 12 1"
            position = Position(fen, strict_fen=True)
            with patch.object(manager, "probe_root", wraps=manager.probe_root) as probe:
                searcher = Searcher(
                    position,
                    TranspositionTable(1),
                    syzygy=manager,
                    config=SearchConfig(),
                    searchmoves=None,
                )
                best_move, _pv = searcher.search_with_pv(max_depth=3, silent=True)

            self.assertTrue(probe.called, "Root Syzygy probe path was not entered")
            self.assertIsNotNone(best_move)
            legal = {
                move_to_uci(move)
                for move in Position(fen, strict_fen=True).legal_moves()
            }
            self.assertIn(move_to_uci(best_move), legal)
        finally:
            manager.set_path("<empty>")

    def test_white_queenside_castling_tracks_rook_at_actual_d1_square(self):
        position = Position(
            "r3k3/8/8/8/8/8/8/R3K3 w Q - 0 1",
            strict_fen=True,
        )
        move = uci_to_move(position, "e1c1")
        self.assertIsNotNone(move)
        after = clone_position(position)
        after.make_move(move)

        self.assertEqual(after.board[square_index("d1")], "R")
        self.assertEqual(after.board[square_index("a1")], ".")
        reasons = _protection_reasons(position, move, after)
        rook_reasons = [
            item for item in reasons
            if item["square"] == "d1" and item["piece"] == "R"
        ]
        self.assertTrue(rook_reasons, reasons)
        self.assertEqual(rook_reasons[0]["code"], "piece_saved")
        self.assertIn("التبييت", rook_reasons[0]["text"])

    def test_black_queenside_castling_tracks_rook_at_actual_d8_square(self):
        position = Position(
            "r3k3/8/8/8/8/8/8/R3K3 b q - 0 1",
            strict_fen=True,
        )
        move = uci_to_move(position, "e8c8")
        self.assertIsNotNone(move)
        after = clone_position(position)
        after.make_move(move)

        self.assertEqual(after.board[square_index("d8")], "r")
        self.assertEqual(after.board[square_index("a8")], ".")
        reasons = _protection_reasons(position, move, after)
        rook_reasons = [
            item for item in reasons
            if item["square"] == "d8" and item["piece"] == "r"
        ]
        self.assertTrue(rook_reasons, reasons)
        self.assertEqual(rook_reasons[0]["code"], "piece_saved")
        self.assertIn("التبييت", rook_reasons[0]["text"])

if __name__ == "__main__":
    unittest.main()
