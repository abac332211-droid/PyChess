import unittest
from unittest.mock import patch

from educational_arrows.server import (
    automatic_game_status,
    build_uci_position_command,
    claim_draw_payload,
    draw_claim_options,
    game_state_payload,
    play_payload,
    replay_game_history,
)
from pychess_engine.position import Position, uci_to_move

START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
KNIGHT_LOOP = ["g1f3", "g8f6", "f3g1", "f6g8"]


class GameHistoryTests(unittest.TestCase):
    def test_complete_history_rebuilds_repetition_context(self):
        pos, normalized = replay_game_history(KNIGHT_LOOP * 2)
        self.assertEqual(normalized, KNIGHT_LOOP * 2)
        self.assertEqual(pos.to_fen().split()[:4], START_FEN.split()[:4])
        self.assertEqual(pos.halfmove, 8)
        self.assertEqual(pos.fullmove, 5)
        self.assertEqual(pos.repetition_count(), 3)

    def test_fen_without_matching_complete_history_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "FEN does not match"):
            game_state_payload({"fen": START_FEN.replace(" w ", " b "), "moves": []})

    def test_invalid_and_truncated_history_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Illegal UCI move"):
            replay_game_history(["e2e5"])
        with self.assertRaisesRegex(ValueError, "complete game history"):
            replay_game_history(None)

    def test_threefold_is_claimable_but_not_automatic(self):
        pos, moves = replay_game_history(KNIGHT_LOOP * 2)
        state = game_state_payload({"fen": pos.to_fen(), "moves": moves})
        self.assertIsNone(state["status"])
        self.assertTrue(state["claimable"]["threefold"])
        self.assertFalse(state["claimable"]["fiftyMove"])

    def test_fivefold_repetition_is_automatic(self):
        pos, moves = replay_game_history(KNIGHT_LOOP * 4)
        state = game_state_payload({"fen": pos.to_fen(), "moves": moves})
        self.assertEqual(state["status"], "fivefold_repetition")
        self.assertEqual(state["message"], "تعادل تلقائي: تكررت الوضعية خمس مرات")
        self.assertFalse(state["claimable"]["threefold"])

    def test_claim_can_be_based_on_declared_next_move_for_threefold(self):
        pos = Position(START_FEN)
        first = uci_to_move(pos, "g1f3")
        pos.make_move(first)
        intended = uci_to_move(pos, "g8f6")
        undo = pos.make_move(intended)
        repeated_hash = pos.hash
        pos.unmake_move(intended, undo)
        # Model two prior occurrences of the intended successor position.
        pos.history = [repeated_hash, 0, repeated_hash, pos.hash]
        pos.halfmove = 3
        options = draw_claim_options(pos)
        self.assertIn("g8f6", options["claimMoves"]["threefold"])

    def test_fifty_move_claim_available_now_and_by_intended_quiet_move(self):
        base = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -"
        at_99 = Position(base + " 99 50")
        options = draw_claim_options(at_99)
        self.assertFalse(options["claimable"]["fiftyMove"])
        self.assertIn("g1f3", options["claimMoves"]["fiftyMove"])

        at_100 = Position(base + " 100 50")
        self.assertTrue(draw_claim_options(at_100)["claimable"]["fiftyMove"])

    def test_seventyfive_move_rule_is_automatic(self):
        pos = Position("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 150 76")
        self.assertEqual(automatic_game_status(pos), "seventyfive_moves")

    def test_checkmate_takes_precedence_over_seventyfive_move_rule(self):
        pos = Position("7k/6Q1/6K1/8/8/8/8/8 b - - 150 76")
        self.assertEqual(automatic_game_status(pos), "checkmate")

    def test_threefold_claim_ends_game_without_playing_another_move(self):
        pos, moves = replay_game_history(KNIGHT_LOOP * 2)
        result = claim_draw_payload({"fen": pos.to_fen(), "moves": moves, "kind": "threefold"})
        self.assertEqual(result["status"], "threefold_claim")
        self.assertEqual(result["moves"], moves)
        self.assertEqual(result["fen"], pos.to_fen())

    def test_75_move_rule_ends_after_human_move_without_engine_reply(self):
        start = START_FEN.rsplit(" ", 2)[0] + " 149 76"
        with patch("educational_arrows.server.ENGINE.best_move_for_level") as engine:
            result = play_payload({
                "fen": start,
                "startFen": start,
                "moves": [],
                "move": "g1f3",
                "depth": 1,
            })
        engine.assert_not_called()
        self.assertEqual(result["status"], "seventyfive_moves")
        self.assertIsNone(result["engineMove"])
        self.assertEqual(result["moves"], ["g1f3"])

    def test_intended_move_that_checkmates_cannot_be_used_for_fifty_move_claim(self):
        start = START_FEN.rsplit(" ", 2)[0] + " 99 50"
        with patch(
            "educational_arrows.server.automatic_game_status",
            side_effect=[None, "checkmate"],
        ):
            with self.assertRaisesRegex(ValueError, "لا تتوفر شروط المطالبة"):
                claim_draw_payload({
                    "fen": start,
                    "startFen": start,
                    "moves": [],
                    "kind": "fiftyMove",
                    "intendedMove": "g1f3",
                })

    def test_play_rejects_a_previously_claimed_draw(self):
        pos, moves = replay_game_history(KNIGHT_LOOP * 2)
        claim = {"kind": "threefold", "intendedMove": None}
        with patch("educational_arrows.server.ENGINE.best_move_for_level") as engine:
            with self.assertRaisesRegex(ValueError, "claimed draw"):
                play_payload({
                    "fen": pos.to_fen(),
                    "startFen": START_FEN,
                    "moves": moves,
                    "claim": claim,
                    "move": "e2e4",
                    "depth": 1,
                })
        engine.assert_not_called()

    def test_75_move_rule_ends_after_engine_reply(self):
        start = START_FEN.rsplit(" ", 2)[0] + " 148 75"
        completed_search = {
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
        with patch(
            "educational_arrows.server.ENGINE.best_move_analysis_for_level",
            return_value=completed_search,
        ):
            result = play_payload({
                "fen": start,
                "startFen": start,
                "moves": [],
                "move": "g1f3",
                "depth": 1,
            })
        self.assertEqual(result["status"], "seventyfive_moves")
        self.assertEqual(result["moves"], ["g1f3", "g8f6"])

    def test_fivefold_automatic_draw_is_checked_after_engine_reply(self):
        history = KNIGHT_LOOP * 3 + ["g1f3", "g8f6"]
        pos, _ = replay_game_history(history)
        completed_search = {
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
        with patch(
            "educational_arrows.server.ENGINE.best_move_analysis_for_level",
            return_value=completed_search,
        ):
            # Black declines the available optional claim with a completed
            # positive score; the actual reply then completes the fifth repeat.
            result = play_payload({
                "fen": pos.to_fen(),
                "startFen": START_FEN,
                "moves": history,
                "move": "f3g1",
                "depth": 1,
            })
        self.assertEqual(result["status"], "fivefold_repetition")
        self.assertEqual(result["moves"][-2:], ["f3g1", "f6g8"])

    def test_claimed_result_is_revalidated_after_page_reload(self):
        pos, moves = replay_game_history(KNIGHT_LOOP * 2)
        claimed = claim_draw_payload({
            "fen": pos.to_fen(),
            "moves": moves,
            "kind": "threefold",
        })
        restored = game_state_payload({
            "fen": claimed["fen"],
            "moves": claimed["moves"],
            "claim": claimed["claim"],
        })
        self.assertEqual(restored["status"], "threefold_claim")
        self.assertEqual(restored["claim"], claimed["claim"])

    def test_uci_position_builder_preserves_complete_history_and_checks_fen(self):
        moves = KNIGHT_LOOP * 2
        pos, normalized = replay_game_history(moves)
        command = build_uci_position_command(
            START_FEN,
            normalized,
            expected_fen=pos.to_fen(),
        )
        self.assertTrue(command.startswith("position fen " + START_FEN + " moves "))
        self.assertTrue(command.endswith(" ".join(moves)))
        with self.assertRaisesRegex(ValueError, "FEN does not match"):
            build_uci_position_command(START_FEN, moves, expected_fen=START_FEN)

    def test_uci_position_builder_rejects_illegal_history(self):
        with self.assertRaisesRegex(ValueError, "Illegal UCI move"):
            build_uci_position_command(START_FEN, ["e2e5"])

    def test_play_payload_passes_full_move_history_to_engine(self):
        history = KNIGHT_LOOP * 2
        pos, _ = replay_game_history(history)
        with patch("educational_arrows.server.ENGINE.best_move_for_level", return_value="e7e5") as best_move:
            result = play_payload({
                "fen": pos.to_fen(),
                "startFen": START_FEN,
                "moves": history,
                "move": "e2e4",
                "depth": 1,
            })
        kwargs = best_move.call_args.kwargs
        self.assertEqual(kwargs["start_fen"], START_FEN)
        self.assertEqual(kwargs["history"], history + ["e2e4"])
        self.assertEqual(result["moves"], history + ["e2e4", "e7e5"])

    def test_play_round_trip_returns_both_moves_and_complete_history(self):
        with patch("educational_arrows.server.ENGINE.best_move_for_level", return_value="e7e5"):
            result = play_payload({
                "fen": START_FEN,
                "moves": [],
                "move": "e2e4",
                "depth": 1,
            })
        self.assertEqual(result["moves"], ["e2e4", "e7e5"])
        self.assertEqual(result["humanMove"], "e2e4")
        self.assertEqual(result["engineMove"], "e7e5")
        self.assertEqual(result["halfmoveClock"], 0)
        self.assertIsNone(result["status"])


    def test_modern_claim_string_round_trips_and_blocks_play(self):
        history = KNIGHT_LOOP * 2
        pos, _ = replay_game_history(history)
        claimed = claim_draw_payload({
            "fen": pos.to_fen(),
            "history": history,
            "claim": "threefold_repetition",
        })
        self.assertEqual(claimed["claim"], "threefold_repetition")
        self.assertIsNone(claimed["announcedMove"])

        restored = game_state_payload({
            "fen": pos.to_fen(),
            "history": history,
            "claim": claimed["claim"],
            "announcedMove": claimed["announcedMove"],
        })
        self.assertEqual(restored["status"], "threefold_claim")
        self.assertEqual(restored["fen"], pos.to_fen())
        self.assertEqual(restored["history"], history)

        with self.assertRaisesRegex(ValueError, "previously claimed draw"):
            play_payload({
                "fen": pos.to_fen(),
                "history": history,
                "move": "e2e4",
                "claim": claimed["claim"],
                "announcedMove": claimed["announcedMove"],
            })

    def test_announced_fifty_move_claim_round_trips_and_blocks_play(self):
        fen = "4k3/8/8/8/8/8/3R4/4K3 w - - 99 50"
        claimed = claim_draw_payload({
            "fen": fen,
            "claim": "fifty_moves",
            "move": "d2d3",
        })
        self.assertEqual(claimed["claim"], "fifty_moves")
        self.assertEqual(claimed["announcedMove"], "d2d3")
        self.assertEqual(claimed["fen"], fen)

        restored = game_state_payload({
            "fen": fen,
            "claim": claimed["claim"],
            "announcedMove": claimed["announcedMove"],
        })
        self.assertEqual(restored["status"], "fifty_moves_claim")
        self.assertEqual(restored["announcedMove"], "d2d3")
        self.assertEqual(restored["fen"], fen)
        self.assertEqual(restored["history"], None)

        with self.assertRaisesRegex(ValueError, "previously claimed draw"):
            play_payload({
                "fen": fen,
                "move": "e1d1",
                "claim": claimed["claim"],
                "announcedMove": claimed["announcedMove"],
            })

    def test_legacy_claim_record_remains_restorable(self):
        history = KNIGHT_LOOP * 2
        pos, _ = replay_game_history(history)
        claimed = claim_draw_payload({
            "fen": pos.to_fen(),
            "history": history,
            "kind": "threefold",
        })
        self.assertIsInstance(claimed["claim"], dict)
        restored = game_state_payload({
            "fen": pos.to_fen(),
            "history": history,
            "claim": claimed["claim"],
        })
        self.assertEqual(restored["status"], "threefold_claim")
        self.assertEqual(restored["claim"], claimed["claim"])

    def test_human_claim_string_is_rejected_on_black_turn(self):
        history = ["e2e4"]
        pos, _ = replay_game_history(history)
        unclaimed = game_state_payload({"fen": pos.to_fen(), "history": history})
        self.assertIsNone(unclaimed["status"])
        with self.assertRaisesRegex(ValueError, "White's turn"):
            game_state_payload({
                "fen": pos.to_fen(),
                "history": history,
                "claim": "threefold_repetition",
            })



    def test_engine_draw_claim_restores_only_on_black_turn_and_blocks_play(self):
        fen = "4k3/8/8/8/8/8/3R4/4K3 b - - 100 50"
        engine_claim = {"claim": "fifty_moves", "move": None}
        restored = game_state_payload({
            "fen": fen,
            "status": "draw_claimed_by_engine",
            "drawClaimedByEngine": engine_claim,
        })
        self.assertEqual(restored["status"], "draw_claimed_by_engine")
        self.assertEqual(restored["drawClaimedByEngine"], engine_claim)

        with self.assertRaisesRegex(ValueError, "previously claimed draw"):
            play_payload({
                "fen": fen,
                "status": "draw_claimed_by_engine",
                "drawClaimedByEngine": engine_claim,
                "move": "e8d8",
            })

        white_to_move = "4k3/8/8/8/8/8/3R4/4K3 w - - 100 50"
        with self.assertRaisesRegex(ValueError, "engine's turn"):
            game_state_payload({
                "fen": white_to_move,
                "status": "draw_claimed_by_engine",
                "drawClaimedByEngine": engine_claim,
            })



if __name__ == "__main__":
    unittest.main()
