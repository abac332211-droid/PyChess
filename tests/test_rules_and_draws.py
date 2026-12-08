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
        opposite_colour = Position("8/7k/8/8/3B4/8/2B5/4K3 w - - 0 1")
        self.assertTrue(same_colour.is_insufficient_material())
        self.assertFalse(opposite_colour.is_insufficient_material())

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

