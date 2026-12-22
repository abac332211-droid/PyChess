from .constants import START_FEN
from .position import move_to_uci

PERFT_SUITE = [
    ("Start", START_FEN, [20, 400, 8902, 197281]),
    ("Kiwipete", "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1", [48, 2039, 97862]),
    ("Position 3", "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1", [14, 191, 2812, 43238]),
    ("Position 4", "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1", [6, 264, 9467, 422333]),
    ("Position 5", "rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8", [44, 1486, 62379]),
    ("Position 6", "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10", [46, 2079, 89890]),
]


def _validate_depth(depth, minimum):
    if isinstance(depth, bool) or not isinstance(depth, int):
        raise TypeError("depth must be an integer")
    if depth < minimum:
        if minimum == 0:
            raise ValueError("depth must be a non-negative integer")
        raise ValueError("depth must be an integer greater than or equal to 1")


def perft(pos, depth):
    _validate_depth(depth, minimum=0)
    if depth == 0:
        return 1
    moves = pos.legal_moves()
    if depth == 1:
        return len(moves)
    total = 0
    for m in moves:
        undo = pos.make_move(m)
        total += perft(pos, depth - 1)
        pos.unmake_move(m, undo)
    return total


def perft_divide(pos, depth):
    _validate_depth(depth, minimum=1)
    results, total = {}, 0
    for m in pos.legal_moves():
        undo = pos.make_move(m)
        cnt = perft(pos, depth - 1)
        pos.unmake_move(m, undo)
        results[move_to_uci(m)] = cnt
        total += cnt
    return results, total
