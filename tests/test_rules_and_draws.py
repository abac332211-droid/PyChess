import unittest
from pychess_engine.book import OpeningBook
from pychess_engine.position import Position, move_to_uci, uci_to_move


class TestRulesAndDraws(unittest.TestCase):
    def test_opening_book_all_lines_valid(self):
        self.assertGreater(len(OpeningBook().entries), 10)

    def test_fen_validation_rejects_bad_inputs(self):
        bad_fens = [
            "", "8/8/8/8/8/8/8/8 w - - 0 1", "4k3/8/8/8/8/8/8/4K2K w - - 0 1",
            "4k2P/8/8/8/8/8/8/4K3 w - - 0 1", "4k3/8/8/8/8/8/8/4K3 w K - 0 1",
            "4k3/8/8/8/8/8/8/4K3 w - e3 0 1", "4k3/8/8/8/8/8/8/4K3 w - e6 0 1",
            "4k3/8/8/3pP3/8/8/8/4K3 w - d6 3 10", "4k3/4K3/8/8/8/8/8/8 w - - 0 1",
            "4k3/8/8/8/8/8/4R3/4K3 w - - 0 1", "rnbqkbnr/pppppppp/44/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
            "rnbqkbnr/pppppppp/٧/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
        ]
        for fen in bad_fens:
            with self.subTest(fen=fen):
                with self.assertRaises(ValueError):
                    Position(fen, strict_fen=True)

    def test_strict_fen_rejects_more_than_eight_pawns_per_side(self):
        valid_white = "4k3/8/8/8/8/8/PPPPPPPP/4K3 w - - 0 1"
        valid_black = "4k3/pppppppp/8/8/8/8/8/4K3 w - - 0 1"
        too_many_white = "4k3/8/8/8/8/P7/PPPPPPPP/4K3 w - - 0 1"
        too_many_black = "4k3/pppppppp/p7/8/8/8/8/4K3 w - - 0 1"

        self.assertEqual(Position(valid_white, strict_fen=True).to_fen(), valid_white)
        self.assertEqual(Position(valid_black, strict_fen=True).to_fen(), valid_black)

        for fen, color in (
            (too_many_white, "white"),
            (too_many_black, "black"),
        ):
            with self.subTest(color=color):
                with self.assertRaisesRegex(ValueError, f"too many {color} pawns"):
                    Position(fen, strict_fen=True)

        # The explicit compatibility mode retains its historical permissiveness.
        self.assertEqual(
            Position(too_many_white, strict_fen=False).to_fen(),
            too_many_white,
        )

    def test_rejected_excess_pawn_fen_does_not_mutate_existing_position(self):
        position = Position()
        before = (
            position.to_fen(),
            position.hash,
            list(position.history),
            position.rep_floor,
            position.rep_context,
        )
        invalid = "4k3/8/8/8/8/P7/PPPPPPPP/4K3 w - - 0 1"
        with self.assertRaisesRegex(ValueError, "too many white pawns"):
            position.load_fen(invalid, strict=True)
        after = (
            position.to_fen(),
            position.hash,
            list(position.history),
            position.rep_floor,
            position.rep_context,
        )
        self.assertEqual(after, before)

    def test_strict_fen_counters_require_ascii_decimal_digits(self):
        valid = "4k3/8/8/8/8/8/8/4K3 w - - 0 1"
        invalid = (
            "4k3/8/8/8/8/8/8/4K3 w - - ١ 1",
            "4k3/8/8/8/8/8/8/4K3 w - - 0 １",
            "4k3/8/8/8/8/8/8/4K3 w - - +0 1",
            "4k3/8/8/8/8/8/8/4K3 w - - 0 +1",
            "4k3/8/8/8/8/8/8/4K3 w - - 1_0 1",
            "4k3/8/8/8/8/8/8/4K3 w - - 0 1_0",
        )
        self.assertEqual(Position(valid, strict_fen=True).to_fen(), valid)
        for fen in invalid:
            with self.subTest(fen=fen):
                with self.assertRaisesRegex(ValueError, "ASCII decimal digits"):
                    Position(fen, strict_fen=True)

    def test_strict_fen_requires_six_fields_and_permissive_mode_pads(self):
        complete_fen = "4k3/8/8/8/8/8/8/4K3 w - - 0 1"
        fields = complete_fen.split()
        for field_count in range(2, 6):
            with self.subTest(field_count=field_count):
                with self.assertRaisesRegex(ValueError, "exactly 6 fields"):
                    Position(" ".join(fields[:field_count]), strict_fen=True)

        pos = Position()
        before = (pos.to_fen(), pos.hash, pos.history[:], pos.rep_context)
        with self.assertRaisesRegex(ValueError, "exactly 6 fields"):
            pos.load_fen(" ".join(fields[:2]), strict=True)
        self.assertEqual(
            (pos.to_fen(), pos.hash, pos.history, pos.rep_context),
            before,
        )

        # Short FEN remains an explicit compatibility mode, not the default.
        permissive = Position(" ".join(fields[:2]), strict_fen=False)
        self.assertEqual(permissive.to_fen(), complete_fen)

    def test_rejected_fen_with_side_not_to_move_in_check_restores_position(self):
        pos = Position()
        for token in ("g1f3", "g8f6"):
            pos.make_move(uci_to_move(pos, token))

        before = (
            pos.to_fen(),
            pos.hash,
            list(pos.history),
            pos.rep_floor,
            pos.rep_context,
        )
        # The black rook checks the white king while Black is to move.
        invalid_fen = "k3r3/8/8/8/8/8/8/4K3 b - - 0 1"
        with self.assertRaisesRegex(ValueError, "Side not to move is in check"):
            pos.load_fen(invalid_fen, strict=True)

        after = (
            pos.to_fen(),
            pos.hash,
            list(pos.history),
            pos.rep_floor,
            pos.rep_context,
        )
        self.assertEqual(after, before)

    def test_castling_rights_lost_on_rook_capture(self):
        pos = Position("r3k2r/8/8/8/8/8/6b1/R3K2R b KQkq - 0 1")
        pos.make_move(uci_to_move(pos, "g2h1"))
        self.assertEqual(pos.castling, "Qkq")

    def test_pinned_en_passant_is_illegal(self):
        pos_v = Position("8/8/8/2k5/2pP4/8/8/2R3K1 b - d3 0 1")
        self.assertNotIn("c4d3", [move_to_uci(m) for m in pos_v.legal_moves()])
        pos_h = Position("8/8/8/1K1pP2r/8/8/8/4k3 w - d6 0 1")
        self.assertNotIn("e5d6", [move_to_uci(m) for m in pos_h.legal_moves()])

    def test_twofold_vs_threefold_repetition(self):
        pos = Position()
        seq = ["g1f3", "g8f6", "f3g1", "f6g8"]
        for s in seq:
            pos.make_move(uci_to_move(pos, s))
        self.assertEqual(pos.repetition_count(), 2)
        self.assertFalse(pos.is_threefold())
        self.assertFalse(pos.is_search_repetition(ply=0))
        self.assertTrue(pos.is_search_repetition(ply=4))
        for s in seq:
            pos.make_move(uci_to_move(pos, s))
        self.assertEqual(pos.repetition_count(), 3)
        self.assertTrue(pos.is_threefold())

    def test_insufficient_material(self):
        self.assertTrue(Position("8/8/8/4k3/8/4K3/8/8 w - - 0 1").is_insufficient_material())
        self.assertTrue(Position("8/8/8/4k3/8/4K1N1/8/8 w - - 0 1").is_insufficient_material())
        self.assertTrue(Position("7b/8/8/8/4k3/8/8/B3K3 w - - 0 1").is_insufficient_material())
        self.assertFalse(Position("6b1/8/8/8/4k3/8/8/B3K3 w - - 0 1").is_insufficient_material())

    def test_two_same_colour_bishops_vs_bare_king_are_insufficient(self):
        same_colour = Position("8/7k/8/8/3B4/8/1B6/4K3 w - - 0 1")
        opposite_colour = Position("8/7k/8/8/2BB4/8/8/4K3 w - - 0 1")
        self.assertTrue(same_colour.is_insufficient_material())
        self.assertFalse(opposite_colour.is_insufficient_material())

    def test_two_knights_vs_bare_king_are_not_assumed_to_be_a_dead_position(self):
        # FIDE dead-position semantics ask whether mate is possible by any
        # legal sequence, not whether the stronger side can force mate.
        position = Position("k7/8/8/8/8/8/8/4KNN1 w - - 0 1")
        self.assertFalse(position.is_insufficient_material())

    def test_uci_parser_rejects_non_string_inputs(self):
        pos = Position()
        for value in (None, 1, True, [], {}, object()):
            self.assertIsNone(uci_to_move(pos, value))

    def test_fen_board_digits_are_ascii_only(self):
        for digit in ("٠", "١", "٢", "٣", "٤", "٥", "٦", "٧", "٨", "٩", "１"):
            fen = f"4k3/8/8/8/8/8/{digit}7/4K3 w - - 0 1"
            with self.subTest(digit=digit):
                with self.assertRaises(ValueError):
                    Position(fen, strict_fen=True)
        valid = Position("4k3/8/8/8/8/8/8/4K3 w - - 0 1")
        self.assertEqual(valid.board[0], ".")


    def test_threefold_claim_is_exposed_when_current_position_has_occurred_three_times(self):
        pos = Position()
        cycle = ("g1f3", "g8f6", "f3g1", "f6g8")
        for token in cycle * 2:
            pos.make_move(uci_to_move(pos, token))
        self.assertEqual(pos.repetition_count(), 3)
        self.assertIn("threefold_repetition", pos.claimable_draws())
        self.assertIn(
            {"claim": "threefold_repetition", "move": None},
            pos.draw_claim_options(),
        )

    def test_twofold_position_does_not_offer_a_false_threefold_claim(self):
        pos = Position()
        cycle = ("g1f3", "g8f6", "f3g1", "f6g8")
        for token in cycle:
            pos.make_move(uci_to_move(pos, token))
        self.assertEqual(pos.repetition_count(), 2)
        self.assertNotIn("threefold_repetition", pos.claimable_draws())

    def test_claimable_fifty_moves_now_and_by_announced_non_zeroing_move(self):
        at_99 = Position("4k3/8/8/8/8/8/3R4/4K3 w - - 99 50")
        self.assertTrue(at_99.can_claim_fifty_moves())
        options = at_99.draw_claim_options()
        self.assertTrue(any(
            option["claim"] == "fifty_moves" and option["move"] is not None
            for option in options
        ))

        at_100 = Position("4k3/8/8/8/8/8/3R4/4K3 w - - 100 50")
        self.assertIn("fifty_moves", at_100.claimable_draws())
        self.assertTrue(any(
            option["claim"] == "fifty_moves" and option["move"] is None
            for option in at_100.draw_claim_options()
        ))

    def test_current_claim_does_not_hide_announced_fifty_move_claim(self):
        start_fen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 91 1"
        pos = Position(start_fen, strict_fen=True)
        cycle = ("g1f3", "g8f6", "f3g1", "f6g8")
        for token in cycle * 2:
            move = uci_to_move(pos, token)
            self.assertIsNotNone(move, token)
            pos.make_move(move)

        self.assertEqual(pos.halfmove, 99)
        self.assertTrue(pos.is_threefold())
        options = pos.draw_claim_options()
        self.assertIn({"claim": "threefold_repetition", "move": None}, options)
        self.assertIn({"claim": "fifty_moves", "move": "b1a3"}, options)

    def test_automatic_fivefold_and_seventyfive_move_draws(self):
        pos = Position()
        cycle = ("g1f3", "g8f6", "f3g1", "f6g8")
        for token in cycle * 4:
            pos.make_move(uci_to_move(pos, token))
        self.assertEqual(pos.repetition_count(), 5)
        self.assertEqual(pos.automatic_draw_status(), "fivefold_repetition")

        seventyfive = Position("4k3/8/8/8/8/8/3R4/4K3 w - - 150 80")
        self.assertEqual(seventyfive.automatic_draw_status(), "seventyfive_moves")

    def test_mate_precedes_seventyfive_move_draw_and_dead_positions_are_terminal(self):
        mate = Position("6rk/5Npp/8/8/8/8/8/6K1 b - - 150 60")
        self.assertEqual(mate.automatic_draw_status(), "checkmate")
        dead = Position("8/8/8/4k3/8/4K3/8/8 w - - 0 1")
        self.assertEqual(dead.automatic_draw_status(), "dead_position")

    def test_make_unmake_preserves_repetition_context_after_claim_scan(self):
        pos = Position()
        cycle = ("g1f3", "g8f6", "f3g1", "f6g8")
        for token in cycle:
            pos.make_move(uci_to_move(pos, token))
        before = (pos.to_fen(), pos.hash, list(pos.history), pos.rep_floor)
        pos.draw_claim_options()
        after = (pos.to_fen(), pos.hash, list(pos.history), pos.rep_floor)
        self.assertEqual(after, before)
