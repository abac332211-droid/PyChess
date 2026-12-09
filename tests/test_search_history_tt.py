import unittest

from pychess_engine.constants import INF
from pychess_engine.position import Position, uci_to_move
from pychess_engine.search import SearchConfig, Searcher, transposition_key
from pychess_engine.tt import TT_EXACT, TranspositionTable


def make_position(tokens):
    position = Position()
    for token in tokens:
        move = uci_to_move(position, token)
        if move is None:
            raise AssertionError(f"Illegal test move: {token}")
        position.make_move(move)
    return position


class TestSearchHistoryTtIntegration(unittest.TestCase):
    def test_shared_tt_does_not_transfer_exact_score_between_legal_histories(self):
        knight_cycle = ("g1f3", "g8f6", "f3g1", "f6g8")
        repeated = make_position(knight_cycle * 2)
        alternative = make_position((
            "g1f3", "g8f6", "b1c3", "b8c6",
            "f3g1", "f6g8", "c3b1", "c6b8",
        ))

        # Both legal histories reach the same board and halfmove clock,
        # but a continuation differs in whether it becomes a search repetition.
        self.assertEqual(repeated.to_fen(), alternative.to_fen())
        self.assertEqual(repeated.hash, alternative.hash)
        self.assertEqual(repeated.halfmove, alternative.halfmove)
        self.assertEqual(repeated.repetition_count(), 3)
        self.assertEqual(alternative.repetition_count(), 2)

        for position in (repeated, alternative):
            for token in ("g1f3", "g8f6"):
                move = uci_to_move(position, token)
                self.assertIsNotNone(move)
                position.make_move(move)

        self.assertEqual(repeated.to_fen(), alternative.to_fen())
        self.assertEqual(repeated.hash, alternative.hash)
        self.assertEqual(repeated.halfmove, alternative.halfmove)
        self.assertTrue(repeated.is_search_repetition(2))
        self.assertFalse(alternative.is_search_repetition(2))
        self.assertNotEqual(
            transposition_key(repeated, ply=2),
            transposition_key(alternative, ply=2),
        )

        shared_tt = TranspositionTable(1)
        sentinel = 87654
        shared_tt.store(
            transposition_key(repeated, ply=2),
            8,
            sentinel,
            TT_EXACT,
            None,
            2,
        )
        config = SearchConfig(
            use_tt=True,
            use_quiesce=False,
            use_null_move=False,
            use_lmr=False,
            use_pvs=False,
            use_aspiration=False,
            use_killers_history=False,
        )
        before = (
            alternative.to_fen(), alternative.hash,
            alternative.history[:], alternative.rep_context,
        )
        shared_score = Searcher(alternative, shared_tt, config=config).negamax(
            1, -INF, INF, 2
        )
        fresh_score = Searcher(
            alternative, TranspositionTable(1), config=config
        ).negamax(1, -INF, INF, 2)

        self.assertEqual(shared_score, fresh_score)
        self.assertNotEqual(shared_score, sentinel)
        self.assertEqual(
            (
                alternative.to_fen(), alternative.hash,
                alternative.history, alternative.rep_context,
            ),
            before,
        )


if __name__ == "__main__":
    unittest.main()
