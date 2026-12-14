import unittest
from unittest.mock import patch

from educational_arrows import server as app
from educational_arrows.server import build_uci_position_command
from pychess_engine.position import Position, move_to_uci, uci_to_move


class RecordingEngine:
    def __init__(self):
        self.analyze_history = None
        self.analyze_start_fen = None
        self.play_history = None
        self.play_start_fen = None

    def analyze_moves(
        self, fen, moves, depth, client_id=None, request_id=None,
        history=None, start_fen=None,
    ):
        self.analyze_history = None if history is None else list(history)
        self.analyze_start_fen = start_fen
        return {"stale": False, "fen": fen, "depth": depth, "moves": []}

    def best_move(
        self, fen, depth=4, client_id=None, request_id=None,
        history=None, start_fen=None, moves=None,
    ):
        effective_history = history if history is not None else moves
        self.play_history = None if effective_history is None else list(effective_history)
        self.play_start_fen = start_fen
        return "a7a6"

    def best_move_for_level(self, fen, level=3, client_id=None, request_id=None,
                             history=None, start_fen=None):
        return self.best_move(fen, history=history, start_fen=start_fen)

    def best_move_analysis_for_level(self, fen, level=3, client_id=None, request_id=None,
                                     history=None, start_fen=None):
        best = self.best_move(fen, history=history, start_fen=start_fen)
        return {
            "move": best, "bestmove": best, "multipv_complete": True,
            "info": {"score": {"kind": "cp", "value": 100},
                     "depth": app.OPPONENT_PROFILES[level]["depth"],
                     "multipv": 1, "pv": [best]},
        }


class TestGameHistoryPropagation(unittest.TestCase):
    def setUp(self):
        self.history = ["g1f3", "g8f6"]
        self.position = Position(app.START_FEN)
        for token in self.history:
            self.position.make_move(uci_to_move(self.position, token))
        self.fen = self.position.to_fen()
        self.engine = RecordingEngine()

    def test_analyze_payload_passes_the_validated_history_to_engine(self):
        with patch.object(app, "ENGINE", self.engine):
            app.analyze_payload({
                "fen": self.fen, "history": self.history, "from": "b1", "depth": 1,
            })
        self.assertEqual(self.engine.analyze_history, self.history)

    def test_play_payload_accepts_black_draw_claim_only_after_completed_neutral_search(self):
        fen = "4k3/8/8/8/8/8/3R4/4K3 w - - 98 60"
        human_move = uci_to_move(Position(fen), "d2d3")
        self.assertIsNotNone(human_move)
        after_human = Position(fen)
        after_human.make_move(human_move)
        self.assertTrue(
            any(option["claim"] == "fifty_moves" for option in after_human.draw_claim_options())
        )

        class ClaimAwareEngine:
            def __init__(self):
                self.searched_history = None
                self.best_move_called = False

            def best_move_analysis(self, current_fen, depth=4, client_id=None,
                                   request_id=None, history=None, start_fen=None, moves=None):
                position = Position(current_fen)
                legal = position.legal_moves()
                self.assert_nonempty = bool(legal)
                self.searched_history = history
                return {
                    "bestmove": move_to_uci(legal[0]),
                    "info": {
                        "score": {"kind": "cp", "value": 0},
                        "depth": depth,
                        "multipv": 1,
                    },
                }

            def best_move_analysis_for_level(self, current_fen, level=3, client_id=None,
                                             request_id=None, history=None, start_fen=None):
                result = self.best_move_analysis(
                    current_fen, depth=app.OPPONENT_PROFILES[level]["depth"],
                    client_id=client_id, request_id=request_id,
                    history=history, start_fen=start_fen,
                )
                best = result["bestmove"]
                result["move"] = best
                result["multipv_complete"] = True
                result["info"]["depth"] = app.OPPONENT_PROFILES[level]["depth"]
                result["info"]["pv"] = [best]
                return result

            def best_move(self, *args, **kwargs):
                self.best_move_called = True
                raise AssertionError("A valid completed draw-claim search must own this decision")

        engine = ClaimAwareEngine()
        with patch.object(app, "ENGINE", engine):
            result = app.play_payload({
                "fen": fen,
                "move": "d2d3",
                "depth": 2,
            })

        self.assertEqual(result["status"], "draw_claimed_by_engine")
        self.assertIsNone(result["engineMove"])
        self.assertEqual(result["drawClaimedByEngine"]["claim"], "fifty_moves")
        self.assertFalse(engine.best_move_called)

    def test_game_state_restores_a_modern_engine_draw_claim_only_when_legal(self):
        fen = "4k3/8/8/8/8/8/3R4/4K3 b - - 99 60"
        pos = Position(fen, strict_fen=True)
        option = next(
            option for option in pos.draw_claim_options()
            if option["claim"] == "fifty_moves"
        )
        payload = {
            "fen": fen,
            "history": None,
            "status": "draw_claimed_by_engine",
            "drawClaimedByEngine": {
                "claim": option["claim"],
                "move": option["move"],
            },
        }
        result = app.game_state_payload(payload)
        self.assertEqual(result["status"], "draw_claimed_by_engine")
        self.assertEqual(result["drawClaimedByEngine"], payload["drawClaimedByEngine"])
        self.assertEqual(
            result["claimable"],
            {"threefold": False, "fiftyMove": False},
        )
        self.assertEqual(
            result["claimMoves"],
            {"threefold": [], "fiftyMove": []},
        )
        self.assertIn("طالب المحرك", result["message"])

        invalid = dict(payload)
        invalid["drawClaimedByEngine"] = {"claim": "fifty_moves", "move": "e8e8"}
        with self.assertRaisesRegex(ValueError, "Invalid saved draw claim move"):
            app.game_state_payload(invalid)

    def test_play_payload_does_not_accept_engine_draw_claim_without_completed_matching_depth(self):
        fen = "4k3/8/8/8/8/8/3R4/4K3 w - - 98 60"

        class IncompleteClaimEngine:
            def best_move_analysis(self, current_fen, depth=4, client_id=None,
                                   request_id=None, history=None, start_fen=None, moves=None):
                position = Position(current_fen)
                legal = position.legal_moves()
                return {
                    "bestmove": move_to_uci(legal[0]),
                    "info": {
                        "score": {"kind": "cp", "value": 0},
                        "depth": depth - 1,
                        "multipv": 1,
                    },
                }

            def best_move_analysis_for_level(self, current_fen, level=3, client_id=None,
                                             request_id=None, history=None, start_fen=None):
                result = self.best_move_analysis(
                    current_fen, depth=app.OPPONENT_PROFILES[level]["depth"],
                    client_id=client_id, request_id=request_id,
                    history=history, start_fen=start_fen,
                )
                best = result["bestmove"]
                result["move"] = best
                result["multipv_complete"] = False
                result["info"]["pv"] = [best]
                return result

            def best_move_for_level(self, current_fen, level=3, client_id=None,
                                    request_id=None, history=None, start_fen=None):
                return self.best_move(current_fen, history=history, start_fen=start_fen)

            def best_move(self, current_fen, depth=4, client_id=None,
                          request_id=None, history=None, start_fen=None, moves=None):
                position = Position(current_fen)
                move = position.legal_moves()[0]
                return move_to_uci(move)

        with patch.object(app, "ENGINE", IncompleteClaimEngine()):
            result = app.play_payload({
                "fen": fen,
                "move": "d2d3",
                "depth": 2,
            })

        self.assertEqual(result["status"], None)
        self.assertIsNotNone(result["engineMove"])

    def test_replay_rejects_more_than_2048_history_plies(self):
        with self.assertRaisesRegex(ValueError, "Game history is too long"):
            app.replay_game_history(["invalid"] * 2049)

    def test_declared_custom_start_fen_is_used_to_rebuild_and_analyse_history(self):
        start_fen = "4k3/8/8/8/8/8/3R4/4K3 w - - 12 7"
        origin = Position(start_fen)
        move = uci_to_move(origin, "d2d3")
        self.assertIsNotNone(move)
        origin.make_move(move)
        current_fen = origin.to_fen()
        history = ["d2d3"]

        state = app.game_status_payload({
            "fen": current_fen,
            "startFen": start_fen,
            "history": history,
        })
        self.assertEqual(state["startFen"], start_fen)
        self.assertEqual(state["history"], history)

        with patch.object(app, "ENGINE", self.engine):
            app.analyze_payload({
                "fen": current_fen,
                "startFen": start_fen,
                "history": history,
                "from": "e8",
                "depth": 1,
            })
        self.assertEqual(self.engine.analyze_history, history)
        self.assertEqual(self.engine.analyze_start_fen, start_fen)

    def test_custom_start_fen_uci_command_replays_and_checks_complete_history(self):
        start_fen = "4k3/8/8/8/8/8/3R4/4K3 w - - 12 7"
        expected = Position(start_fen)
        expected.make_move(uci_to_move(expected, "d2d3"))
        command = build_uci_position_command(
            start_fen,
            ["d2d3"],
            expected_fen=expected.to_fen(),
        )
        self.assertEqual(
            command,
            "position fen " + start_fen + " moves d2d3",
        )
        with self.assertRaisesRegex(ValueError, "FEN does not match"):
            build_uci_position_command(
                start_fen,
                ["d2d3"],
                expected_fen=start_fen,
            )

    def test_play_payload_forwards_custom_start_fen_to_engine(self):
        start_fen = "4k3/8/8/8/8/8/3R4/4K3 w - - 12 7"

        class CustomOriginEngine:
            def __init__(self):
                self.start_fen = None
                self.history = None

            def best_move(self, fen, depth=4, client_id=None, request_id=None,
                          history=None, start_fen=None, moves=None):
                self.start_fen = start_fen
                self.history = history if history is not None else moves
                self.position = Position(fen)
                return "e8f8"

            def best_move_for_level(self, fen, level=3, client_id=None, request_id=None,
                                    history=None, start_fen=None):
                return self.best_move(fen, history=history, start_fen=start_fen)

        engine = CustomOriginEngine()
        with patch.object(app, "ENGINE", engine):
            result = app.play_payload({
                "fen": start_fen,
                "startFen": start_fen,
                "history": [],
                "move": "d2d3",
                "depth": 1,
            })
        self.assertEqual(engine.start_fen, start_fen)
        self.assertEqual(engine.history, ["d2d3"])
        self.assertEqual(result["startFen"], start_fen)
        self.assertEqual(result["history"], ["d2d3", "e8f8"])

    def test_play_payload_includes_human_move_before_engine_search(self):
        with patch.object(app, "ENGINE", self.engine):
            result = app.play_payload({
                "fen": self.fen, "history": self.history, "move": "b1c3", "depth": 1,
            })
        self.assertEqual(self.engine.play_history, self.history + ["b1c3"])
        self.assertEqual(result["history"], self.history + ["b1c3", "a7a6"])


if __name__ == "__main__":
    unittest.main()
