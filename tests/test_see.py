import unittest
from unittest.mock import patch

from pychess_engine.position import Position, uci_to_move
from pychess_engine.search import SearchConfig, Searcher
from pychess_engine.see import _attackers_to, _value, static_exchange_eval
from pychess_engine.tt import TranspositionTable


def see_for(fen, token):
    pos = Position(fen, strict_fen=True)
    move = uci_to_move(pos, token)
    if move is None:
        raise AssertionError(f"Illegal test move: {token}")
    before = (pos.to_fen(), pos.hash, pos.history[:], pos.rep_context)
    score = static_exchange_eval(pos, move)
    after = (pos.to_fen(), pos.hash, pos.history[:], pos.rep_context)
    if before != after:
        raise AssertionError("SEE mutated the caller's Position")
    return pos, move, score


class TestStaticExchangeEvaluation(unittest.TestCase):
    def test_undefended_queen_capture_is_positive(self):
        _pos, _move, score = see_for(
            "4k3/8/8/4q3/3P4/8/8/4K3 w - - 0 1",
            "d4e5",
        )
        self.assertEqual(score, 900)

    def test_queen_takes_pawn_and_is_recaptured_by_pawn(self):
        _pos, _move, score = see_for(
            "4k3/8/2p1n3/3p4/4Q3/8/8/4K3 w - - 0 1",
            "e4d5",
        )
        self.assertEqual(score, -800)

    def test_xray_rook_recapture_is_discovered_after_target_capture(self):
        _pos, _move, score = see_for(
            "k3r3/8/8/8/4p3/8/8/4R2K w - - 0 1",
            "e1e4",
        )
        self.assertEqual(score, -400)

    def test_pinned_knight_is_not_counted_as_a_legal_recapturer(self):
        _pos, _move, score = see_for(
            "4k3/8/2n5/1B2p3/4R3/8/8/K7 w - - 0 1",
            "e4e5",
        )
        self.assertEqual(score, 100)

    def test_en_passant_removal_opens_rook_xray(self):
        _pos, _move, score = see_for(
            "k3r3/8/8/3Pp3/8/8/8/7K w - e6 0 1",
            "d5e6",
        )
        self.assertEqual(score, 0)

    def test_capture_promotion_includes_material_promotion_gain(self):
        _pos, _move, score = see_for(
            "1r5k/P7/8/8/8/8/8/7K w - - 0 1",
            "a7b8q",
        )
        self.assertEqual(score, 1300)

    def test_favorable_value_capture_uses_cheap_mvv_lva_path(self):
        pos = Position("4k3/8/8/3p4/4P3/8/8/4K3 w - - 0 1")
        move = uci_to_move(pos, "e4d5")
        self.assertIsNotNone(move)
        searcher = Searcher(pos, TranspositionTable(1), config=SearchConfig(use_see_ordering=True))
        with patch("pychess_engine.search.static_exchange_eval", side_effect=AssertionError("SEE should be skipped")):
            score = searcher._score_move(move, 0, None)
        self.assertEqual(score, 800000 + 100 * 100 - 100)

    def test_king_remains_last_attacker_when_evalfile_sets_king_value_to_zero(self):
        values = {"P": 100, "N": 320, "B": 330, "R": 500, "Q": 900, "K": 0}
        board = ["."] * 64
        board[43] = "P"  # d3 pawn attacks e4
        board[44] = "K"  # e3 king also attacks e4
        self.assertGreater(_value("K", values), _value("P", values))
        self.assertEqual(_attackers_to(board, 36, True, values), [43, 44])

    def test_default_search_keeps_mvv_lva_and_does_not_invoke_see(self):
        pos = Position("4k3/8/2p1n3/3p4/4Q3/8/8/4K3 w - - 0 1")
        move = uci_to_move(pos, "e4d5")
        self.assertIsNotNone(move)
        searcher = Searcher(pos, TranspositionTable(1))
        self.assertFalse(searcher.config.use_see_ordering)
        with patch("pychess_engine.search.static_exchange_eval", side_effect=AssertionError("SEE must be opt-in")):
            score = searcher._score_move(move, 0, None)
        self.assertEqual(score, 800000 + 100 * 100 - 900)

    def test_capture_ordering_moves_losing_exchanges_below_killers(self):
        pos = Position("4k3/8/2p1n3/3p4/4Q3/8/8/4K3 w - - 0 1")
        move = uci_to_move(pos, "e4d5")
        self.assertIsNotNone(move)
        searcher = Searcher(
            pos, TranspositionTable(1), config=SearchConfig(use_see_ordering=True)
        )
        self.assertLess(searcher._score_move(move, 0, None), 700000)

    def test_legal_king_recapture_is_counted(self):
        _pos, _move, score = see_for(
            "8/8/8/4k3/4p3/8/8/K3R3 w - - 0 1",
            "e1e4",
        )
        self.assertEqual(score, -400)

    def test_king_recapture_exposing_it_to_bishop_is_rejected(self):
        _pos, _move, score = see_for(
            "8/8/8/4k3/4p3/8/8/K3R2B w - - 0 1",
            "e1e4",
        )
        self.assertEqual(score, 100)

    def test_recapturing_pawn_promotion_gain_is_included(self):
        _pos, _move, score = see_for(
            "r6k/1p6/8/8/8/7K/8/R7 w - - 0 1",
            "a1a8",
        )
        self.assertEqual(score, -800)


if __name__ == "__main__":
    unittest.main()
