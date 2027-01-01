"""Regression coverage for game-history and terminal-result boundaries."""
import unittest
from unittest.mock import patch

from educational_arrows import server
from pychess_engine.position import Position, move_to_uci, uci_to_move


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



    def test_engine_draw_claim_blocks_full_position_analysis_and_undoes_one_ply(self):
        fen = "5r1k/8/5n2/8/4K3/2B5/8/8 w - - 99 1"
        position = Position(fen, strict_fen=True)
        quiet_white_moves = [
            move for move in position.legal_moves()
            if position.board[move[0]].upper() != "P"
            and position.board[move[1]] == "."
            and move[2] is None
        ]
        self.assertTrue(quiet_white_moves)
        human_uci = move_to_uci(quiet_white_moves[0])
        position.make_move(quiet_white_moves[0])
        self.assertTrue(any(
            option["claim"] == "fifty_moves"
            for option in position.draw_claim_options()
        ))
        black_uci = move_to_uci(position.legal_moves()[0])
        analysis = {
            "move": black_uci,
            "bestmove": black_uci,
            "multipv_complete": True,
            "info": {
                "depth": server.OPPONENT_PROFILES[3]["depth"],
                "multipv": 1,
                "score": {"kind": "cp", "value": 0},
                "pv": [black_uci],
            },
        }
        client_id = "engine-claim-lifecycle-test"
        root_payload = {
            "fen": fen,
            "startFen": fen,
            "history": [],
            "clientId": client_id,
            "requestId": "engine-claim-play",
            "gameContext": True,
            "gameStatus": None,
            "gameClaim": None,
        }
        self.assertIsNone(server.game_status_payload(root_payload)["status"])

        with patch.object(
            server.EngineBridge, "best_move_analysis_for_level", return_value=analysis
        ):
            played = server.play_payload({
                **root_payload,
                "move": human_uci,
                "opponentLevel": 3,
            })
        self.assertEqual(played["status"], "draw_claimed_by_engine")
        self.assertIsNone(played["engineMove"])
        server._record_game_session_response(root_payload, played)

        with patch.object(server.ENGINE, "best_move_analysis") as best_move:
            with self.assertRaises(server.GameFinishedError):
                server.best_move_payload({
                    "fen": played["fen"],
                    "startFen": fen,
                    "history": played["history"],
                    "clientId": client_id,
                    "requestId": "engine-claim-bestmove",
                    "gameContext": True,
                    # Deliberately omit status/claim: the server session remains
                    # authoritative after the client loses or falsifies its flag.
                })
        best_move.assert_not_called()

        undo_request = {
            "fen": played["fen"],
            "startFen": fen,
            "history": played["history"],
            "clientId": client_id,
            "gameContext": True,
            "gameStatus": played["status"],
            "gameClaim": played["drawClaimedByEngine"],
        }
        undone = server.undo_payload(undo_request)
        self.assertEqual(undone["pliesUndone"], 1)
        self.assertEqual(undone["history"], [])
        self.assertEqual(undone["fen"], fen)
        self.assertIsNone(undone["status"])
        server._record_game_session_response(undo_request, undone)

    def test_human_draw_claim_blocks_analysis_and_undo_cancels_claim_only(self):
        history = KNIGHT_LOOP * 2
        position, normalized = server.replay_game_history(history)
        client_id = "human-claim-lifecycle-test"
        base = {
            "fen": position.to_fen(),
            "startFen": START_FEN,
            "history": normalized,
            "clientId": client_id,
            "requestId": "human-claim-base",
            "gameContext": True,
            "gameStatus": None,
            "gameClaim": None,
        }
        status = server.game_status_payload(base)
        self.assertIsNone(status["status"])
        self.assertTrue(any(
            option["claim"] == "threefold_repetition"
            for option in status["claimOptions"]
        ))

        accepted = server.claim_draw_payload({
            **base,
            "claim": "threefold_repetition",
            "move": None,
        })
        self.assertEqual(accepted["status"], "threefold_repetition")
        server._record_game_session_response(base, accepted)

        with patch.object(server.ENGINE, "best_move_analysis") as best_move:
            with self.assertRaises(server.GameFinishedError):
                server.best_move_payload({
                    "fen": accepted["fen"],
                    "startFen": START_FEN,
                    "history": accepted["history"],
                    "clientId": client_id,
                    "requestId": "human-claim-bestmove",
                    "gameContext": True,
                })
        best_move.assert_not_called()

        undo_request = {
            "fen": accepted["fen"],
            "startFen": START_FEN,
            "history": accepted["history"],
            "clientId": client_id,
            "requestId": "human-claim-undo",
            "gameContext": True,
            "gameStatus": accepted["status"],
            "gameClaim": {
                "claim": accepted["claim"],
                "move": accepted.get("announcedMove"),
            },
        }
        undo = server.undo_payload(undo_request)
        self.assertEqual(undo["pliesUndone"], 0)
        self.assertEqual(undo["fen"], accepted["fen"])
        self.assertEqual(undo["history"], normalized)
        self.assertIsNone(undo["status"])
        self.assertIn("مطالبة", undo["message"])
        self.assertTrue(any(
            option["claim"] == "threefold_repetition"
            for option in undo["claimOptions"]
        ))
        server._record_game_session_response(undo_request, undo)

        with patch.object(server.ENGINE, "best_move_analysis") as best_move:
            best_move.return_value = {
                "bestmove": "e2e4",
                "info": {
                    "depth": 1,
                    "multipv": 1,
                    "score": {"kind": "cp", "value": 10},
                    "pv": ["e2e4"],
                },
            }
            resumed = server.best_move_payload({
                "fen": undo["fen"],
                "startFen": START_FEN,
                "history": undo["history"],
                "clientId": client_id,
                "requestId": "human-claim-resume",
                "gameContext": True,
                "gameStatus": None,
                "gameClaim": None,
                "depth": 1,
            })
        best_move.assert_called_once()
        self.assertEqual(resumed["uci"], "e2e4")

    def test_terminal_game_status_blocks_analysis_for_all_terminal_categories(self):
        fivefold_history = KNIGHT_LOOP * 4
        fivefold_position, fivefold_history = server.replay_game_history(fivefold_history)
        cases = (
            (
                "checkmate",
                "7k/6Q1/6K1/8/8/8/8/8 b - - 0 1",
                [],
            ),
            (
                "stalemate",
                "k7/8/1QK5/8/8/8/8/8 b - - 0 1",
                [],
            ),
            (
                "dead_position",
                "4k3/8/8/8/8/8/8/4K3 w - - 0 1",
                [],
            ),
            (
                "seventyfive_moves",
                "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 150 76",
                [],
            ),
            (
                "fivefold_repetition",
                fivefold_position.to_fen(),
                fivefold_history,
            ),
        )
        for expected, fen, history in cases:
            with self.subTest(status=expected):
                client_id = "terminal-" + expected + "-test"
                payload = {
                    "fen": fen,
                    "startFen": START_FEN if history else fen,
                    "history": history,
                    "clientId": client_id,
                    "requestId": "terminal-" + expected,
                    "gameContext": True,
                    "gameStatus": None,
                    "gameClaim": None,
                }
                status = server.game_status_payload(payload)
                self.assertEqual(status["status"], expected)
                with patch.object(server.ENGINE, "best_move_analysis") as best_move:
                    with self.assertRaises(server.GameFinishedError):
                        server.best_move_payload({
                            **payload,
                            "depth": 1,
                        })
                best_move.assert_not_called()

    def test_client_cannot_forge_a_draw_claim_over_a_live_server_session(self):
        fen = "4k3/8/8/8/8/8/3R4/4K3 b - - 100 50"
        client_id = "forged-claim-lifecycle-test"
        live = {
            "fen": fen,
            "startFen": fen,
            "history": [],
            "clientId": client_id,
            "requestId": "forged-claim",
            "gameContext": True,
            "gameStatus": None,
            "gameClaim": None,
        }
        self.assertIsNone(server.game_status_payload(live)["status"])
        with patch.object(server.ENGINE, "best_move_analysis") as best_move:
            with self.assertRaises(server.GameSessionError):
                server.best_move_payload({
                    **live,
                    "gameStatus": "draw_claimed_by_engine",
                    "gameClaim": {"claim": "fifty_moves", "move": None},
                    "depth": 1,
                })
        best_move.assert_not_called()

    def test_client_cannot_restore_a_claimed_terminal_game_without_server_record(self):
        history = KNIGHT_LOOP * 2
        position, normalized = server.replay_game_history(history)
        with self.assertRaises(server.GameSessionError):
            server.game_status_payload({
                "fen": position.to_fen(),
                "startFen": START_FEN,
                "history": normalized,
                "clientId": "untrusted-restored-claim-test",
                "gameContext": True,
                "gameStatus": "threefold_repetition",
                "gameClaim": {"claim": "threefold_repetition", "move": None},
            })


    def test_status_refresh_cannot_replace_an_active_server_session_position(self):
        client_id = "active-session-position-replacement-test"
        initial = {
            "fen": START_FEN,
            "startFen": START_FEN,
            "history": [],
            "clientId": client_id,
            "requestId": "active-session-play",
            "gameContext": True,
            "gameStatus": None,
            "gameClaim": None,
        }
        opened = server.game_status_payload(initial)
        self.assertIsNone(opened["status"])

        moved = Position(START_FEN, strict_fen=True)
        moved.make_move(uci_to_move(moved, "e2e4"))
        with self.assertRaises(server.GameSessionError):
            server.game_status_payload({
                **initial,
                "fen": moved.to_fen(),
                "history": ["e2e4"],
            })

        with patch.object(server.ENGINE, "best_move_for_level", return_value="g8f6"):
            played = server.play_payload({
                **initial,
                "move": "e2e4",
                "opponentLevel": 3,
            })
        self.assertEqual(played["history"], ["e2e4", "g8f6"])
        server._record_game_session_response(initial, played)
        refreshed = server.game_status_payload({
            **initial,
            "fen": played["fen"],
            "history": played["history"],
        })
        self.assertIsNone(refreshed["status"])
        self.assertEqual(refreshed["history"], ["e2e4", "g8f6"])

    def test_explicit_new_game_reopens_a_terminal_client_session(self):
        client_id = "explicit-new-game-after-terminal-test"
        initial = {
            "fen": "7k/6Q1/6K1/8/8/8/8/8 b - - 0 1",
            "startFen": "7k/6Q1/6K1/8/8/8/8/8 b - - 0 1",
            "history": [],
            "clientId": client_id,
            "gameContext": True,
            "gameStatus": None,
            "gameClaim": None,
        }
        terminal = server.game_status_payload(initial)
        self.assertEqual(terminal["status"], "checkmate")
        with self.assertRaises(server.GameSessionError):
            server.game_status_payload({
                **initial,
                "fen": START_FEN,
                "startFen": START_FEN,
                "history": [],
                "gameStatus": None,
                "gameClaim": None,
            })

        fresh = server.new_game_payload({
            "clientId": client_id,
            "gameContext": True,
            "startFen": START_FEN,
        })
        self.assertEqual(fresh["fen"], START_FEN)
        self.assertEqual(fresh["history"], [])
        self.assertIsNone(fresh["status"])
        resumed = server.game_status_payload({
            "fen": START_FEN,
            "startFen": START_FEN,
            "history": [],
            "clientId": client_id,
            "gameContext": True,
            "gameStatus": None,
            "gameClaim": None,
        })
        self.assertIsNone(resumed["status"])


    def test_terminal_transition_during_best_move_search_discards_search_result(self):
        history = KNIGHT_LOOP * 2
        position, normalized = server.replay_game_history(history)
        client_id = "terminal-during-best-move-test"
        payload = {
            "fen": position.to_fen(),
            "startFen": START_FEN,
            "history": normalized,
            "clientId": client_id,
            "requestId": "terminal-during-search",
            "gameContext": True,
            "gameStatus": None,
            "gameClaim": None,
            "depth": 1,
        }
        active = server.game_status_payload(payload)
        self.assertIsNone(active["status"])

        completed_search = {
            "bestmove": "e2e4",
            "info": {
                "depth": 1,
                "multipv": 1,
                "score": {"kind": "cp", "value": 10},
                "pv": ["e2e4"],
            },
        }

        def finish_game_while_searching(*args, **kwargs):
            claimed = server.claim_draw_payload({
                **payload,
                "claim": "threefold_repetition",
                "move": None,
            })
            server._record_game_session_response(payload, claimed)
            return completed_search

        with patch.object(
            server.ENGINE, "best_move_analysis",
            side_effect=finish_game_while_searching,
        ) as search:
            with self.assertRaises(server.GameFinishedError):
                server.best_move_payload(payload)
        search.assert_called_once()


    def test_stale_play_response_cannot_overwrite_draw_claim_from_another_tab(self):
        history = KNIGHT_LOOP * 2
        position, normalized = server.replay_game_history(history)
        client_id = "stale-play-vs-draw-claim-test"
        base = {
            "fen": position.to_fen(),
            "startFen": START_FEN,
            "history": normalized,
            "clientId": client_id,
            "requestId": "stale-play-request",
            "gameContext": True,
            "gameStatus": None,
            "gameClaim": None,
        }
        opened = server.game_status_payload(base)
        self.assertIsNone(opened["status"])
        self.assertTrue(any(
            option["claim"] == "threefold_repetition"
            for option in opened["claimOptions"]
        ))

        depth = server.OPPONENT_PROFILES[3]["depth"]
        completed_analysis = {
            "move": "g8f6",
            "bestmove": "g8f6",
            "level": 3,
            "depth": depth,
            "multipv_complete": True,
            "info": {
                "depth": depth,
                "multipv": 1,
                "score": {"kind": "cp", "value": 10},
                "pv": ["g8f6"],
            },
        }
        with patch.object(
            server.ENGINE, "best_move_analysis_for_level",
            return_value=completed_analysis,
        ):
            stale_play = server.play_payload({
                **base,
                "move": "g1f3",
                "opponentLevel": 3,
            })
        self.assertEqual(stale_play["history"][-2:], ["g1f3", "g8f6"])

        claim_request = {
            **base,
            "requestId": "draw-claim-from-second-tab",
            "claim": "threefold_repetition",
            "move": None,
        }
        accepted = server.claim_draw_payload(claim_request)
        self.assertEqual(accepted["status"], "threefold_repetition")
        server._record_game_session_response(claim_request, accepted)

        with self.assertRaises(server.GameSessionError):
            server._record_game_session_response(base, stale_play)

        terminal_state = server.game_status_payload({
            **base,
            "gameStatus": "threefold_repetition",
            "gameClaim": {"claim": "threefold_repetition", "move": None},
        })
        self.assertEqual(terminal_state["status"], "threefold_repetition")
        self.assertEqual(terminal_state["history"], normalized)


    def test_stale_play_response_cannot_overwrite_explicit_new_game_with_same_position(self):
        client_id = "stale-play-vs-same-position-reset-test"
        base = {
            "fen": START_FEN,
            "startFen": START_FEN,
            "history": [],
            "clientId": client_id,
            "requestId": "stale-play-before-reset",
            "gameContext": True,
            "gameStatus": None,
            "gameClaim": None,
        }
        opened = server.game_status_payload(base)
        self.assertIsNone(opened["status"])
        original_revision = server._lookup_game_session(client_id)["revision"]

        with patch.object(
            server.ENGINE, "best_move_for_level", return_value="e7e5"
        ):
            stale_play = server.play_payload({
                **base,
                "move": "e2e4",
                "opponentLevel": 3,
            })
        self.assertEqual(
            stale_play["_expectedSessionRevision"],
            original_revision,
        )
        self.assertEqual(stale_play["history"], ["e2e4", "e7e5"])

        reset = server.new_game_payload({
            "clientId": client_id,
            "gameContext": True,
            "startFen": START_FEN,
        })
        self.assertEqual(reset["fen"], START_FEN)
        self.assertEqual(reset["history"], [])
        reset_revision = server._lookup_game_session(client_id)["revision"]
        self.assertGreater(reset_revision, original_revision)

        with self.assertRaisesRegex(server.GameSessionError, "أُعيد إنشاء جلسة المباراة"):
            server._record_game_session_response(base, stale_play)

        current = server.game_status_payload(base)
        self.assertEqual(current["fen"], START_FEN)
        self.assertEqual(current["history"], [])
        self.assertIsNone(current["status"])
        self.assertEqual(
            server._lookup_game_session(client_id)["revision"],
            reset_revision,
        )



if __name__ == "__main__":
    unittest.main()
