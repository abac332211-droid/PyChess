import random
import unittest
from pychess_engine.constants import START_FEN, compute_zobrist
from pychess_engine.position import Position, move_to_uci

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
            h0, fen0, hist0 = pos.hash, pos.to_fen(), pos.history[:]
            assert_full_state(self, pos, "init")
            legal = pos.legal_moves()
            self.assertEqual((pos.hash, pos.to_fen(), pos.history), (h0, fen0, hist0))
            for m in legal:
                u = move_to_uci(m)
                undo = pos.make_move(m)
                assert_full_state(self, pos, f"after make_move({u})")
                pos.unmake_move(m, undo)
                assert_full_state(self, pos, f"after unmake_move({u})")
                self.assertEqual((pos.hash, pos.to_fen(), pos.history), (h0, fen0, hist0))

    def test_random_playout_and_reverse_unmake(self):
        rng = random.Random(2026)
        for seed_fen in self.FENS:
            pos = Position(seed_fen)
            snapshots, stack = [], []
            for _ in range(30):
                legal = pos.legal_moves()
                if not legal:
                    break
                snapshots.append((pos.hash, pos.to_fen(), pos.history[:]))
                m = rng.choice(legal)
                undo = pos.make_move(m)
                assert_full_state(self, pos, f"random step {move_to_uci(m)}")
                stack.append((m, undo))
            while stack:
                m, undo = stack.pop()
                eh, ef, ehist = snapshots.pop()
                pos.unmake_move(m, undo)
                assert_full_state(self, pos, f"reverse unmake {move_to_uci(m)}")
                self.assertEqual((pos.hash, pos.to_fen(), pos.history), (eh, ef, ehist))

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
