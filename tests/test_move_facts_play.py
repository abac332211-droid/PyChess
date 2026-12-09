import unittest
from unittest.mock import patch

from educational_arrows import server as app
from educational_arrows.server import move_facts, play_payload, undo_payload, StaleRequestError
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
        with patch.object(app.ENGINE, "best_move_for_level", return_value="e7e5"):
            result = play_payload(payload)
        self.assertEqual(result["engineMove"], "e7e5")
        self.assertIsNone(result["status"])
        final = Position(result["fen"], strict_fen=True)
        self.assertEqual(final.turn, "w")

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


class TestUndoPayload(unittest.TestCase):
    @staticmethod
    def position_for(history):
        position = Position(app.START_FEN, strict_fen=True)
        for index, token in enumerate(history):
            move = uci_to_move(position, token)
            if move is None:
                raise AssertionError(f"Invalid fixture move at {index}: {token}")
            position.make_move(move)
        return position

    def test_undo_rewinds_the_human_move_and_black_reply_together(self):
        history = ["e2e4", "e7e5", "g1f3", "b8c6"]
        current = self.position_for(history)
        expected = self.position_for(history[:-2])
        result = undo_payload({"fen": current.to_fen(), "history": history})
        self.assertEqual(result["fen"], expected.to_fen())
        self.assertEqual(result["history"], history[:-2])
        self.assertEqual(result["pliesUndone"], 2)
        self.assertIsNone(result["status"])

    def test_undo_rewinds_only_the_final_white_move_after_checkmate(self):
        # Scholar's mate: the final white move ends the game before Black replies.
        history = ["e2e4", "e7e5", "f1c4", "b8c6", "d1h5", "g8f6", "h5f7"]
        current = self.position_for(history)
        self.assertEqual(current.turn, "b")
        self.assertTrue(current.in_check())
        self.assertFalse(current.has_legal_move())
        expected = self.position_for(history[:-1])
        result = undo_payload({"fen": current.to_fen(), "history": history})
        self.assertEqual(result["fen"], expected.to_fen())
        self.assertEqual(result["history"], history[:-1])
        self.assertEqual(result["pliesUndone"], 1)
        self.assertIn("لم يصدر رد", result["message"])

    def test_undo_rejects_unknown_or_empty_history(self):
        with self.assertRaisesRegex(ValueError, "history"):
            undo_payload({"fen": app.START_FEN})
        with self.assertRaisesRegex(ValueError, "no moves"):
            undo_payload({"fen": app.START_FEN, "history": []})


if __name__ == "__main__":
    unittest.main()
