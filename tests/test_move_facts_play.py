import unittest
from unittest.mock import patch

from educational_arrows import server as app
from educational_arrows.server import move_facts, play_payload, claim_draw_payload, StaleRequestError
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

    def test_en_passant_capture(self):
        facts = self.facts_for("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1", "e5d6")
        self.assertIn("تلتقط بيدق", facts)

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
        with patch.object(app.ENGINE, "best_move", return_value="e7e5"):
            result = play_payload(payload)
        self.assertEqual(result["engineMove"], "e7e5")
        self.assertIsNone(result["status"])
        final = Position(result["fen"], strict_fen=True)
        self.assertEqual(final.turn, "w")

    def test_move_history_is_replayed_for_engine_and_returned_to_browser(self):
        history = ["g1f3", "g8f6", "f3g1", "f6g8"]
        replayed = Position(app.START_FEN, strict_fen=True)
        for uci in history:
            move = uci_to_move(replayed, uci)
            self.assertIsNotNone(move)
            replayed.make_move(move)
        payload = {
            "fen": replayed.to_fen(), "move": "e2e4", "depth": 2,
            "historyBaseFen": app.START_FEN, "history": history,
        }
        with patch.object(app.ENGINE, "best_move", return_value="e7e5") as engine:
            result = play_payload(payload)
        self.assertEqual(result["history"], payload["history"] + ["e2e4", "e7e5"])
        self.assertEqual(engine.call_args.kwargs["history_base_fen"], app.START_FEN)
        self.assertEqual(engine.call_args.kwargs["history"], result["history"])

    def test_history_that_does_not_reproduce_fen_is_rejected(self):
        payload = {
            "fen": app.START_FEN, "move": "e2e4", "depth": 2,
            "historyBaseFen": app.START_FEN, "history": ["g1f3"],
        }
        with self.assertRaisesRegex(ValueError, "does not reproduce"):
            play_payload(payload)

    def test_seventy_five_move_rule_is_automatic_before_engine_reply(self):
        base = "4k3/8/8/8/8/3R4/8/4K3 w - - 149 75"
        payload = {
            "fen": base, "move": "d3d4", "depth": 2,
            "historyBaseFen": base, "history": [],
        }
        with patch.object(app.ENGINE, "best_move") as engine:
            result = play_payload(payload)
        engine.assert_not_called()
        self.assertEqual(result["status"], "draw_seventy_five_move")
        self.assertEqual(Position(result["fen"]).halfmove, 150)

    def test_fifty_move_claim_after_engine_reply(self):
        base = "4k3/8/8/8/8/3R4/8/4K3 w - - 99 50"
        payload = {
            "fen": base, "move": "d3d4", "depth": 2,
            "historyBaseFen": base, "history": [],
        }
        with patch.object(app.ENGINE, "best_move", return_value="e8f8"):
            result = play_payload(payload)
        self.assertEqual(result["status"], "draw_claimable")
        self.assertEqual(Position(result["fen"]).halfmove, 101)
        claim = claim_draw_payload({
            "fen": result["fen"], "historyBaseFen": base, "history": result["history"]
        })
        self.assertEqual(claim["status"], "draw_claimed")
        self.assertIn("الخمسين", claim["message"])

    def test_threefold_claim_uses_full_game_history(self):
        history = ["g1f3", "g8f6", "f3g1", "f6g8"] * 2
        replayed = Position(app.START_FEN, strict_fen=True)
        for uci in history:
            move = uci_to_move(replayed, uci)
            self.assertIsNotNone(move)
            replayed.make_move(move)
        claim = claim_draw_payload({
            "fen": replayed.to_fen(), "historyBaseFen": app.START_FEN, "history": history
        })
        self.assertEqual(claim["status"], "draw_claimed")
        self.assertEqual(claim["drawClaimReason"], "threefold_repetition")

    def test_fivefold_repetition_is_automatic(self):
        cycle = ["g1f3", "g8f6", "f3g1", "f6g8"]
        pos = Position()
        for uci in cycle * 4:
            move = uci_to_move(pos, uci)
            self.assertIsNotNone(move)
            pos.make_move(move)
        self.assertEqual(app._automatic_game_result(pos, True)[0], "draw_fivefold_repetition")

    def test_terminal_checkmate_is_returned_without_engine_move(self):
        payload = {
            "fen": "7k/6pp/5KQ1/8/8/8/8/8 w - - 0 1",
            "move": "g6g7", "depth": 2,
        }
        with patch.object(app.ENGINE, "best_move") as engine:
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
        with patch.object(app.ENGINE, "best_move") as engine:
            result = play_payload(payload)
        engine.assert_not_called()
        self.assertEqual(result["status"], "stalemate")
        self.assertIsNone(result["engineMove"])
        self.assertIn("جمود", result["message"])

    def test_missing_or_illegal_engine_reply_is_a_real_failure(self):
        payload = {"fen": app.START_FEN, "move": "e2e4", "depth": 2}
        for reply in (None, "e2e5"):
            with self.subTest(reply=reply):
                with patch.object(app.ENGINE, "best_move", return_value=reply):
                    with self.assertRaises(RuntimeError):
                        play_payload(payload)
        self.assertEqual(payload["fen"], app.START_FEN)

    def test_intentional_cancel_remains_stale_and_distinct_from_engine_failure(self):
        payload = {
            "fen": app.START_FEN, "move": "e2e4", "depth": 2,
            "clientId": "test-client", "requestId": 2,
        }
        with patch.object(app.ENGINE, "best_move", side_effect=StaleRequestError("cancelled")):
            with self.assertRaises(StaleRequestError):
                play_payload(payload)
        with patch.object(app.ENGINE, "best_move", side_effect=RuntimeError("engine failure")):
            with self.assertRaisesRegex(RuntimeError, "engine failure"):
                play_payload(payload)
        self.assertEqual(payload["fen"], app.START_FEN)


if __name__ == "__main__":
    unittest.main()
