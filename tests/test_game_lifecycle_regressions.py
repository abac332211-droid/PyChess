"""Regression coverage for game-history and terminal-result boundaries."""
import unittest
from unittest.mock import patch

from educational_arrows import server
from pychess_engine.position import Position, uci_to_move


START_FEN = server.START_FEN
KNIGHT_LOOP = ["g1f3", "g8f6", "f3g1", "f6g8"]


class TestGameLifecycleRegressions(unittest.TestCase):
    def test_threefold_claim_by_announced_move_is_available(self):
        pos = Position(START_FEN)
        pos.make_move(uci_to_move(pos, "g1f3"))
        intended = uci_to_move(pos, "g8f6")
        undo = pos.make_move(intended)
        repeated_hash = pos.hash
        pos.unmake_move(intended, undo)

        # Synthetic prior occurrences isolate the announced-successor rule:
        # the current position is not threefold, but g8f6 would be.
        pos.history = [repeated_hash, 0, repeated_hash, pos.hash]
        pos.halfmove = 3
        self.assertFalse(pos.is_threefold())
        self.assertIn(
            {"claim": "threefold_repetition", "move": "g8f6"},
            pos.draw_claim_options(),
        )

    def test_announced_fifty_move_claim_restores_with_current_threefold_claim(self):
        start_fen = START_FEN.rsplit(" ", 2)[0] + " 91 1"
        history = KNIGHT_LOOP * 2
        position = Position(start_fen, strict_fen=True)
        for token in history:
            move = uci_to_move(position, token)
            self.assertIsNotNone(move, token)
            position.make_move(move)

        self.assertEqual(position.turn, "w")
        self.assertEqual(position.halfmove, 99)
        self.assertTrue(position.is_threefold())
        accepted = server.claim_draw_payload({
            "fen": position.to_fen(),
            "startFen": start_fen,
            "history": history,
            "claim": "fifty_moves",
            "move": "b1a3",
        })
        self.assertEqual(accepted["status"], "fifty_moves")
        saved_claim = {
            "claim": accepted["claim"],
            "move": accepted["announcedMove"],
        }

        restored = server.game_state_payload({
            "fen": accepted["fen"],
            "startFen": start_fen,
            "history": history,
            "claim": saved_claim,
        })
        self.assertEqual(restored["status"], "fifty_moves_claim")
        with self.assertRaisesRegex(ValueError, "Cannot continue after"):
            server._reject_continuation_after_claim(position, saved_claim)

    def test_seventyfive_move_draw_after_human_move_skips_engine(self):
        fen = START_FEN.rsplit(" ", 2)[0] + " 149 76"
        with patch.object(server.ENGINE, "best_move_for_level", side_effect=AssertionError("engine must not be called")) as best:
            result = server.play_payload({
                "fen": fen,
                "history": None,
                "move": "g1f3",
                "depth": 2,
            })
        best.assert_not_called()
        self.assertEqual(result["status"], "seventyfive_moves")
        self.assertEqual(result["humanMove"], "g1f3")
        self.assertIsNone(result["engineMove"])

    def test_seventyfive_move_draw_after_engine_reply(self):
        fen = START_FEN.rsplit(" ", 2)[0] + " 148 75"
        completed_analysis = {
            "move": "g8f6",
            "bestmove": "g8f6",
            "level": 3,
            "depth": 3,
            "multipv_complete": True,
            "info": {
                "depth": 3,
                "multipv": 1,
                "score": {"kind": "cp", "value": 25},
                "pv": ["g8f6"],
            },
        }
        with patch.object(server.ENGINE, "best_move_analysis_for_level", return_value=completed_analysis) as analyse:
            result = server.play_payload({
                "fen": fen,
                "history": None,
                "move": "g1f3",
                "depth": 2,
            })
        analyse.assert_called_once()
        self.assertEqual(result["engineMove"], "g8f6")
        self.assertEqual(result["status"], "seventyfive_moves")

    def test_fivefold_repetition_is_checked_after_engine_reply(self):
        history = KNIGHT_LOOP * 3 + ["g1f3", "g8f6"]
        pos = Position(START_FEN)
        for token in history:
            pos.make_move(uci_to_move(pos, token))
        self.assertEqual(pos.turn, "w")

        completed_analysis = {
            "move": "f6g8",
            "bestmove": "f6g8",
            "level": 3,
            "depth": 3,
            "multipv_complete": True,
            "info": {
                "depth": 3,
                "multipv": 1,
                "score": {"kind": "cp", "value": 25},
                "pv": ["f6g8"],
            },
        }
        with patch.object(server.ENGINE, "best_move_analysis_for_level", return_value=completed_analysis) as analyse:
            result = server.play_payload({
                "fen": pos.to_fen(),
                "history": history,
                "move": "f3g1",
                "depth": 4,
            })
        analyse.assert_called_once()
        self.assertEqual(result["engineMove"], "f6g8")
        self.assertEqual(result["status"], "fivefold_repetition")
        self.assertEqual(result["history"][-2:], ["f3g1", "f6g8"])

    def test_fifty_move_claim_remains_available_after_engine_reply(self):
        fen = "4k3/8/8/8/8/3R4/8/4K3 w - - 99 50"
        completed_analysis = {
            "move": "e8f8",
            "bestmove": "e8f8",
            "level": 3,
            "depth": 3,
            "multipv_complete": True,
            "nodes": 1480,
            "nps": 29600,
            "elapsedMs": 50,
            "stopReason": "depth_reached",
            "info": {
                "depth": 3,
                "multipv": 1,
                "score": {"kind": "cp", "value": 25},
                "pv": ["e8f8"],
            },
        }
        with patch.object(server.ENGINE, "best_move_analysis_for_level", return_value=completed_analysis) as analyse:
            result = server.play_payload({
                "fen": fen,
                "history": None,
                "move": "d3d4",
                "depth": 2,
            })
        analyse.assert_called_once()
        self.assertIsNone(result["status"])
        self.assertEqual(result["engineMove"], "e8f8")
        self.assertEqual(result["nodes"], 1480)
        self.assertEqual(result["nps"], 29600)
        self.assertEqual(result["elapsedMs"], 50)
        self.assertEqual(result["stopReason"], "depth_reached")
        self.assertIn(
            {"claim": "fifty_moves", "move": None},
            result["claimOptions"],
        )

    def test_announced_fifty_move_claim_is_not_available_when_move_checkmates(self):
        pos = Position("7k/8/5KQ1/8/8/8/8/8 w - - 99 50")
        mate = uci_to_move(pos, "g6g7")
        self.assertIsNotNone(mate)
        undo = pos.make_move(mate)
        self.assertEqual(pos.automatic_draw_status(), "checkmate")
        pos.unmake_move(mate, undo)

        self.assertFalse(any(
            option == {"claim": "fifty_moves", "move": "g6g7"}
            for option in pos.draw_claim_options()
        ))


    def test_play_payload_exposes_telemetry_for_regular_engine_reply(self):
        telemetry = {
            "nodes": 2345,
            "nps": 45678,
            "elapsedMs": 51,
            "stopReason": "depth_reached",
        }
        with patch.object(
            server.ENGINE, "best_move_for_level", return_value="g8f6"
        ) as best_move:
            with patch.object(
                server.ENGINE, "clear_last_search_telemetry"
            ) as clear_telemetry:
                with patch.object(
                    server.ENGINE, "last_search_telemetry", return_value=telemetry
                ) as read_telemetry:
                    result = server.play_payload({
                        "fen": START_FEN,
                        "history": None,
                        "move": "g1f3",
                        "depth": 2,
                    })

        best_move.assert_called_once()
        clear_telemetry.assert_called_once()
        read_telemetry.assert_called_once()
        self.assertEqual(result["humanMove"], "g1f3")
        self.assertEqual(result["engineMove"], "g8f6")
        for field, expected in telemetry.items():
            self.assertEqual(result[field], expected)


if __name__ == "__main__":
    unittest.main()
