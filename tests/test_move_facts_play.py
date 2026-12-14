import unittest
from unittest.mock import patch

from educational_arrows import server as app
from educational_arrows.server import move_facts, play_payload, StaleRequestError
from pychess_engine.position import Position, uci_to_move


class TestMoveFacts(unittest.TestCase):
    def facts_for(self, fen, uci):
        pos = Position(fen, strict_fen=True)
        before = (pos.to_fen(), pos.hash, list(pos.history), pos.rep_floor)
        move = uci_to_move(pos, uci)
        self.assertIsNotNone(move, uci)
        result = move_facts(pos, move)
        after = (pos.to_fen(), pos.hash, list(pos.history), pos.rep_floor)
        self.assertEqual(after, before, "move_facts must restore every position field")
        return result

    def test_ordinary_capture(self):
        facts = self.facts_for("4k3/8/p7/8/8/8/8/R3K3 w - - 0 1", "a1a6")
        self.assertIn("تلتقط بيدق", facts)

    def test_en_passant_capture_reports_victim_and_landing_squares_for_white(self):
        facts = self.facts_for("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1", "e5d6")
        self.assertIn("بالتجاوز من d5 إلى d6", facts)

    def test_en_passant_capture_reports_victim_and_landing_squares_for_black(self):
        facts = self.facts_for("4k3/8/8/8/3Pp3/8/8/4K3 b - d3 0 1", "e4d3")
        self.assertIn("بالتجاوز من d4 إلى d3", facts)

    def test_ordinary_capture_reports_the_captured_piece_square(self):
        facts = self.facts_for("4k3/8/p7/8/8/8/8/R3K3 w - - 0 1", "a1a6")
        self.assertIn("على المربع a6", facts)

    def test_quiet_move_facts_abstain_from_inventing_an_advantage_reason(self):
        facts = self.facts_for(app.START_FEN, "e2e4")
        self.assertIn("لم تثبت الوقائع القانونية المباشرة", facts)
        self.assertIn("لا يكفي تقييم المحرك أو الخط الرئيسي وحدهما", facts)
        self.assertNotIn("الأفضلية هنا مستندة", facts)

    def test_promotion_and_check(self):
        facts = self.facts_for("4k3/P7/8/8/8/8/8/4K3 w - - 0 1", "a7a8q")
        self.assertIn("ترقية البيدق إلى وزير", facts)
        self.assertIn("إعطاء كش", facts)

    def test_castling(self):
        facts = self.facts_for("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1", "e1g1")
        self.assertIn("تنفيذ التبييت", facts)

    def test_giving_check(self):
        facts = self.facts_for("4k3/8/8/8/8/8/8/3RK3 w - - 0 1", "d1d8")
        self.assertIn("إعطاء كش", facts)

    def test_terminal_facts_distinguish_checkmate_from_check_and_stalemate(self):
        mate = self.facts_for("7k/6pp/5KQ1/8/8/8/8/8 w - - 0 1", "g6g7")
        self.assertIn("كش مات", mate)
        self.assertNotIn("إعطاء كش", mate)

        stalemate = self.facts_for("k7/8/2K5/1Q6/8/8/8/8 w - - 0 1", "b5b6")
        self.assertIn("التسبب في جمود", stalemate)

    def test_move_facts_reject_an_illegal_move(self):
        pos = Position(app.START_FEN, strict_fen=True)
        with self.assertRaisesRegex(ValueError, "legal move"):
            move_facts(pos, (52, 28, None))

    def test_move_facts_report_check_and_seventyfive_move_draw_together(self):
        pos = Position("4k3/8/8/8/8/8/8/R3K3 w - - 149 75", strict_fen=True)
        move = uci_to_move(pos, "a1a8")
        self.assertIsNotNone(move)
        facts = move_facts(pos, move)
        self.assertIn("إعطاء كش", facts)
        self.assertIn("تعادل تلقائي بقاعدة الخمس والسبعين نقلة", facts)

    def test_exception_during_facts_restores_position(self):
        pos = Position("4k3/8/8/8/8/8/p7/R3K3 w - - 0 1", strict_fen=True)
        move = uci_to_move(pos, "a1a2")
        self.assertIsNotNone(move)
        before = (pos.to_fen(), pos.hash, list(pos.history), pos.rep_floor)
        with patch.object(pos, "in_check", side_effect=RuntimeError("injected check failure")):
            with self.assertRaisesRegex(RuntimeError, "injected"):
                move_facts(pos, move)
        after = (pos.to_fen(), pos.hash, list(pos.history), pos.rep_floor)
        self.assertEqual(after, before)


class TestPlayPayload(unittest.TestCase):
    def test_normal_reply_returns_white_to_move_position(self):
        payload = {
            "fen": app.START_FEN, "move": "e2e4", "depth": 2,
            "clientId": "test-client", "requestId": 1,
        }
        with patch.object(app.ENGINE, "best_move_for_level", return_value="e7e5"):
            result = play_payload(payload)
        self.assertEqual(result["engineMove"], "e7e5")
        self.assertIsNone(result["status"])
        final = Position(result["fen"], strict_fen=True)
        self.assertEqual(final.turn, "w")

    def test_engine_plays_winning_capture_instead_of_claiming_fifty_move_draw(self):
        payload = {
            "fen": "7k/8/8/8/8/8/p7/1R5K w - - 99 60",
            "move": "h1g1",
            "depth": 2,
        }
        analysis = {
            "bestmove": "a2b1q",
            "info": {
                "depth": 2,
                "multipv": 1,
                "score": {"kind": "cp", "value": 450},
                "pv": ["a2b1q"],
            },
        }
        with patch.object(app.ENGINE, "best_move_analysis_for_level", return_value=analysis) as search:
            with patch.object(app.ENGINE, "best_move_for_level") as ordinary_search:
                result = play_payload(payload)
        search.assert_called_once()
        ordinary_search.assert_not_called()
        self.assertEqual(result["engineMove"], "a2b1q")
        self.assertIsNone(result["status"])
        final = Position(result["fen"], strict_fen=True)
        self.assertEqual(final.halfmove, 0)
        self.assertEqual(final.turn, "w")

    def test_partial_search_score_does_not_trigger_a_draw_claim(self):
        payload = {
            "fen": "7k/8/8/8/8/8/p7/1R5K w - - 99 60",
            "move": "h1g1",
            "depth": 2,
        }
        analysis = {
            "bestmove": "a2b1q",
            "info": {
                "depth": 1,
                "multipv": 1,
                "score": {"kind": "cp", "value": -25},
                "pv": ["a2b1q"],
            },
        }
        with patch.object(app.ENGINE, "best_move_analysis_for_level", return_value=analysis):
            result = play_payload(payload)
        self.assertEqual(result["engineMove"], "a2b1q")
        self.assertIsNone(result["status"])

    def test_play_normalizes_uppercase_promotion_before_persisting_history(self):
        start_fen = "7k/P7/8/8/8/8/8/7K w - - 0 1"
        payload = {
            "fen": start_fen, "startFen": start_fen, "history": [],
            "move": "a7a8Q", "depth": 1,
        }
        with patch.object(app.ENGINE, "best_move_for_level", return_value="h8g7"):
            result = play_payload(payload)
        self.assertEqual(result["humanMove"], "a7a8q")
        self.assertEqual(result["history"][0], "a7a8q")
        command = app.build_uci_position_command(
            start_fen, result["history"], expected_fen=result["fen"]
        )
        self.assertIn("moves a7a8q h8g7", command)

    def test_engine_does_not_accept_ambiguous_mate_zero_as_a_draw_claim(self):
        payload = {
            "fen": "7k/8/8/8/8/8/p7/1R5K w - - 99 60",
            "move": "h1g1",
            "depth": 2,
        }
        analysis = {
            "bestmove": "a2b1q",
            "info": {
                "depth": 2,
                "multipv": 1,
                "score": {"kind": "mate", "value": 0},
                "pv": ["a2b1q"],
            },
        }
        with patch.object(app.ENGINE, "best_move_analysis_for_level", return_value=analysis):
            result = play_payload(payload)
        self.assertEqual(result["engineMove"], "a2b1q")
        self.assertIsNone(result["drawClaimedByEngine"])
        self.assertIsNone(result["status"])

    def test_engine_claims_available_draw_when_best_completed_score_is_not_positive(self):
        payload = {
            "fen": "7k/8/8/8/8/8/p7/1R5K w - - 99 60",
            "move": "h1g1",
            "depth": 2,
        }
        analysis = {
            "bestmove": "a2b1q",
            "multipv_complete": True,
            "info": {
                "depth": app.OPPONENT_PROFILES[3]["depth"],
                "multipv": 1,
                "score": {"kind": "cp", "value": -25},
                "pv": ["a2b1q"],
            },
        }
        with patch.object(app.ENGINE, "best_move_analysis_for_level", return_value=analysis):
            result = play_payload(payload)
        self.assertIsNone(result["engineMove"])
        self.assertEqual(result["status"], "draw_claimed_by_engine")
        self.assertEqual(result["drawClaimedByEngine"]["claim"], "fifty_moves")

    def test_terminal_checkmate_is_returned_without_engine_move(self):
        payload = {
            "fen": "7k/6pp/5KQ1/8/8/8/8/8 w - - 0 1",
            "move": "g6g7", "depth": 2,
        }
        with patch.object(app.ENGINE, "best_move_for_level") as engine:
            result = play_payload(payload)
        engine.assert_not_called()
        self.assertEqual(result["status"], "checkmate")
        self.assertIsNone(result["engineMove"])
        self.assertIn("كش مات", result["message"])

    def test_terminal_stalemate_is_returned_without_engine_move(self):
        payload = {
            "fen": "k7/8/2K5/1Q6/8/8/8/8 w - - 0 1",
            "move": "b5b6", "depth": 2,
        }
        with patch.object(app.ENGINE, "best_move_for_level") as engine:
            result = play_payload(payload)
        engine.assert_not_called()
        self.assertEqual(result["status"], "stalemate")
        self.assertIsNone(result["engineMove"])
        self.assertIn("جمود", result["message"])

    def test_missing_or_illegal_engine_reply_is_a_real_failure(self):
        payload = {"fen": app.START_FEN, "move": "e2e4", "depth": 2}
        for reply in (None, "e2e5"):
            with self.subTest(reply=reply):
                with patch.object(app.ENGINE, "best_move_for_level", return_value=reply):
                    with self.assertRaises(RuntimeError):
                        play_payload(payload)
        self.assertEqual(payload["fen"], app.START_FEN)

    def test_intentional_cancel_remains_stale_and_distinct_from_engine_failure(self):
        payload = {
            "fen": app.START_FEN, "move": "e2e4", "depth": 2,
            "clientId": "test-client", "requestId": 2,
        }
        with patch.object(app.ENGINE, "best_move_for_level", side_effect=StaleRequestError("cancelled")):
            with self.assertRaises(StaleRequestError):
                play_payload(payload)
        with patch.object(app.ENGINE, "best_move_for_level", side_effect=RuntimeError("engine failure")):
            with self.assertRaisesRegex(RuntimeError, "engine failure"):
                play_payload(payload)
        self.assertEqual(payload["fen"], app.START_FEN)


if __name__ == "__main__":
    unittest.main()
