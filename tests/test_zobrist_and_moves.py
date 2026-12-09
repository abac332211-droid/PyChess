import random
import unittest
from pychess_engine.constants import START_FEN, compute_zobrist
from pychess_engine.position import Position, clone_position, move_to_uci

try:
    import chess
    HAS_CHESS = True
except ImportError:
    HAS_CHESS = False


def assert_full_state(tc, pos, label):
    tc.assertEqual(pos.hash, compute_zobrist(pos.board, pos.turn, pos.castling, pos.ep), f"{label}: zobrist mismatch")
    tc.assertTrue(pos.history and pos.history[-1] == pos.hash, f"{label}: history tail mismatch")


class TestZobristAndMoves(unittest.TestCase):
    FENS = [
        START_FEN, "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1",
        "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
        "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
        "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1",
        "rnbqkbnr/ppp1p1pp/8/3pPp2/8/8/PPPP1PPP/RNBQKBNR w KQkq f6 0 3",
        "4k3/8/8/2pP4/8/8/8/4K3 w - c6 0 1",
    ]

    def test_forward_and_restore_all_legal_moves(self):
        for fen in self.FENS:
            pos = Position(fen)
            h0, fen0, hist0, ctx0 = pos.hash, pos.to_fen(), pos.history[:], pos.rep_context
            assert_full_state(self, pos, "init")
            legal = pos.legal_moves()
            self.assertEqual((pos.hash, pos.to_fen(), pos.history), (h0, fen0, hist0))
            for m in legal:
                u = move_to_uci(m)
                undo = pos.make_move(m)
                assert_full_state(self, pos, f"after make_move({u})")
                pos.unmake_move(m, undo)
                assert_full_state(self, pos, f"after unmake_move({u})")
                self.assertEqual((pos.hash, pos.to_fen(), pos.history, pos.rep_context), (h0, fen0, hist0, ctx0))

    def test_random_playout_and_reverse_unmake(self):
        rng = random.Random(2026)
        for seed_fen in self.FENS:
            pos = Position(seed_fen)
            snapshots, stack = [], []
            for _ in range(30):
                legal = pos.legal_moves()
                if not legal:
                    break
                snapshots.append((pos.hash, pos.to_fen(), pos.history[:], pos.rep_context))
                m = rng.choice(legal)
                undo = pos.make_move(m)
                assert_full_state(self, pos, f"random step {move_to_uci(m)}")
                stack.append((m, undo))
            while stack:
                m, undo = stack.pop()
                eh, ef, ehist, ectx = snapshots.pop()
                pos.unmake_move(m, undo)
                assert_full_state(self, pos, f"reverse unmake {move_to_uci(m)}")
                self.assertEqual((pos.hash, pos.to_fen(), pos.history, pos.rep_context), (eh, ef, ehist, ectx))

    @unittest.skipUnless(HAS_CHESS, "python-chess not installed")
    def test_random_games_match_python_chess(self):
        rng = random.Random(99)
        for _ in range(15):
            pos, board = Position(START_FEN), chess.Board()
            for _ in range(40):
                eng_moves = sorted(move_to_uci(m) for m in pos.legal_moves())
                ref_moves = sorted(m.uci() for m in board.legal_moves)
                self.assertEqual(eng_moves, ref_moves, f"Mismatch at {pos.to_fen()}")
                if not eng_moves:
                    break
                chosen = rng.choice(eng_moves)
                for m in pos.legal_moves():
                    if move_to_uci(m) == chosen:
                        pos.make_move(m)
                        break
                board.push_uci(chosen)

    def test_cloned_position_preserves_repetition_context(self):
        pos = Position(START_FEN)
        for uci in ("g1f3", "g8f6", "f3g1", "f6g8"):
            move = next(m for m in pos.legal_moves() if move_to_uci(m) == uci)
            pos.make_move(move)
        cloned = clone_position(pos)
        self.assertEqual(cloned.rep_context, pos.rep_context)
        self.assertEqual(cloned.repetition_count(), pos.repetition_count())

    def test_rejected_fen_load_restores_repetition_context_atomically(self):
        pos = Position(START_FEN)
        for uci in ("g1f3", "g8f6", "f3g1"):
            move = next(m for m in pos.legal_moves() if move_to_uci(m) == uci)
            pos.make_move(move)
        before = (pos.to_fen(), pos.hash, pos.history[:], pos.rep_floor, pos.rep_context)
        with self.assertRaisesRegex(ValueError, "Kings are adjacent"):
            pos.load_fen("8/8/8/8/8/8/4k3/4K3 w - - 0 1", strict=True)
        self.assertEqual(
            (pos.to_fen(), pos.hash, pos.history, pos.rep_floor, pos.rep_context),
            before,
        )

    def test_en_passant_hash_requires_a_legal_capture(self):
        legal_ep = Position("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1")
        legal_no_ep = Position("4k3/8/8/3pP3/8/8/8/4K3 w - - 0 1")
        self.assertIn("e5d6", [move_to_uci(m) for m in legal_ep.legal_moves()])
        self.assertNotEqual(legal_ep.hash, legal_no_ep.hash)

        pinned_ep = Position("8/8/8/2k5/2pP4/8/8/2R3K1 b - d3 0 1")
        pinned_no_ep = Position("8/8/8/2k5/2pP4/8/8/2R3K1 b - - 0 1")
        self.assertNotIn("c4d3", [move_to_uci(m) for m in pinned_ep.legal_moves()])
        self.assertEqual(pinned_ep.hash, pinned_no_ep.hash)

    def test_incremental_hash_ignores_unusable_double_push_ep_square(self):
        pos = Position(START_FEN)
        pos.make_move(next(m for m in pos.legal_moves() if move_to_uci(m) == "e2e4"))
        no_ep = Position(pos.to_fen().replace(" e3 ", " - "))
        self.assertEqual(pos.hash, compute_zobrist(pos.board, pos.turn, pos.castling, pos.ep))
        self.assertEqual(pos.hash, no_ep.hash)
        self.assertEqual(pos.history[-1], no_ep.hash)

