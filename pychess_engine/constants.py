import random

FILES = "abcdefgh"
KNIGHT_DELTAS = [(-2,-1),(-2,1),(-1,-2),(-1,2),(1,-2),(1,2),(2,-1),(2,1)]
KING_DELTAS   = [(-1,-1),(-1,0),(-1,1),(0,-1),(0,1),(1,-1),(1,0),(1,1)]
BISHOP_DIRS   = [(-1,-1),(-1,1),(1,-1),(1,1)]
ROOK_DIRS     = [(-1,0),(1,0),(0,-1),(0,1)]

INF = 10**9
MATE = 100000
MATE_THRESHOLD = MATE - 1000
MAX_PLY = 128

# Keep every static evaluation strictly below the mate-score band. In addition
# to the piece/PST ceiling (87,200 CP), passed-pawn bonuses can add at most
# 62 * 150 = 9,300 CP on an intentionally adversarial 64-square test board.
# The resulting 96,500 CP ceiling remains below MATE_THRESHOLD (99,000).
MAX_PIECE_VALUE_CP = 1200
MAX_PST_VALUE_CP = 200
MAX_STATIC_EVAL_CP = 98000
MAX_KING_VALUE_CP = 20000  # retained for EvalFile compatibility; king material is not evaluated

# A tablebase win/loss is not checkmate. Keep its internal ordering score below
# MATE_THRESHOLD so UCI reports centipawns instead of a false mate distance.
TABLEBASE_WIN_SCORE = MATE_THRESHOLD - MAX_PLY - 1

HISTORY_CAP = 600000
TOTAL_PHASE = 24
START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"

PIECE_CHARS = "PNBRQKpnbrqk"
PIECE_IDX = {c: i for i, c in enumerate(PIECE_CHARS)}
PIECE_VALUES_MG = {"P": 100, "N": 320, "B": 330, "R": 500, "Q": 900, "K": 20000}
PIECE_VALUES_EG = {"P": 120, "N": 310, "B": 340, "R": 550, "Q": 950, "K": 20000}

PST_MG = {
    "P": [0,0,0,0,0,0,0,0, 50,50,50,50,50,50,50,50, 10,10,20,30,30,20,10,10, 5,5,10,25,25,10,5,5,
          0,0,0,20,20,0,0,0, 5,-5,-10,0,0,-10,-5,5, 5,10,10,-20,-20,10,10,5, 0,0,0,0,0,0,0,0],
    "N": [-50,-40,-30,-30,-30,-30,-40,-50, -40,-20,0,0,0,0,-20,-40, -30,0,10,15,15,10,0,-30, -30,5,15,20,20,15,5,-30,
          -30,0,15,20,20,15,0,-30, -30,5,10,15,15,10,5,-30, -40,-20,0,5,5,0,-20,-40, -50,-40,-30,-30,-30,-30,-40,-50],
    "B": [-20,-10,-10,-10,-10,-10,-10,-20, -10,0,0,0,0,0,0,-10, -10,0,5,10,10,5,0,-10, -10,5,5,10,10,5,5,-10,
          -10,0,10,10,10,10,0,-10, -10,10,10,10,10,10,10,-10, -10,5,0,0,0,0,5,-10, -20,-10,-10,-10,-10,-10,-10,-20],
    "R": [0,0,0,0,0,0,0,0, 5,10,10,10,10,10,10,5, -5,0,0,0,0,0,0,-5, -5,0,0,0,0,0,0,-5,
          -5,0,0,0,0,0,0,-5, -5,0,0,0,0,0,0,-5, -5,0,0,0,0,0,0,-5, 0,0,0,5,5,0,0,0],
    "Q": [-20,-10,-10,-5,-5,-10,-10,-20, -10,0,0,0,0,0,0,-10, -10,0,5,5,5,5,0,-10, -5,0,5,5,5,5,0,-5,
          0,0,5,5,5,5,0,-5, -10,5,5,5,5,5,0,-10, -10,0,5,0,0,0,0,-10, -20,-10,-10,-5,-5,-10,-10,-20],
    "K": [-30,-40,-40,-50,-50,-40,-40,-30, -30,-40,-40,-50,-50,-40,-40,-30, -30,-40,-40,-50,-50,-40,-40,-30, -30,-40,-40,-50,-50,-40,-40,-30,
          -20,-30,-30,-40,-40,-30,-30,-20, -10,-20,-20,-20,-20,-20,-20,-10, 20,20,0,0,0,0,20,20, 20,30,10,0,0,10,30,20],
}
PST_EG = {
    "P": [0,0,0,0,0,0,0,0, 80,80,80,80,80,80,80,80, 50,50,50,50,50,50,50,50, 30,30,30,30,30,30,30,30,
          15,15,15,15,15,15,15,15, 5,5,5,5,5,5,5,5, 0,0,0,0,0,0,0,0, 0,0,0,0,0,0,0,0],
    "N": PST_MG["N"][:], "B": PST_MG["B"][:], "R": PST_MG["R"][:], "Q": PST_MG["Q"][:],
    "K": [-50,-40,-30,-20,-20,-30,-40,-50, -30,-20,-10,0,0,-10,-20,-30, -30,-10,20,30,30,20,-10,-30, -30,-10,30,40,40,30,-10,-30,
          -30,-10,30,40,40,30,-10,-30, -30,-10,20,30,30,20,-10,-30, -30,-30,0,0,0,0,-30,-30, -50,-30,-30,-30,-30,-30,-30,-50],
}

_rng = random.Random(0x123456789ABCDEF)
Z_PIECE = [[_rng.getrandbits(64) for _ in range(64)] for _ in range(12)]
Z_TURN = _rng.getrandbits(64)
Z_CASTLE = {c: _rng.getrandbits(64) for c in "KQkq"}
Z_EP = [_rng.getrandbits(64) for _ in range(8)]
# TT-only context: the board hash remains unchanged for repetition detection.
Z_RULE50 = [_rng.getrandbits(64) for _ in range(151)]


def _board_square_attacked(board, target, by_white):
    tf, tr = target % 8, target // 8
    pawn_row = tr + 1 if by_white else tr - 1
    pawn = "P" if by_white else "p"
    if 0 <= pawn_row < 8:
        for df in (-1, 1):
            nf = tf + df
            if 0 <= nf < 8 and board[pawn_row * 8 + nf] == pawn:
                return True
    knight = "N" if by_white else "n"
    for df, dr in KNIGHT_DELTAS:
        nf, nr = tf + df, tr + dr
        if 0 <= nf < 8 and 0 <= nr < 8 and board[nr * 8 + nf] == knight:
            return True
    king = "K" if by_white else "k"
    for df, dr in KING_DELTAS:
        nf, nr = tf + df, tr + dr
        if 0 <= nf < 8 and 0 <= nr < 8 and board[nr * 8 + nf] == king:
            return True
    bishops = ("B", "Q") if by_white else ("b", "q")
    for df, dr in BISHOP_DIRS:
        nf, nr = tf + df, tr + dr
        while 0 <= nf < 8 and 0 <= nr < 8:
            piece = board[nr * 8 + nf]
            if piece != ".":
                if piece in bishops:
                    return True
                break
            nf += df
            nr += dr
    rooks = ("R", "Q") if by_white else ("r", "q")
    for df, dr in ROOK_DIRS:
        nf, nr = tf + df, tr + dr
        while 0 <= nf < 8 and 0 <= nr < 8:
            piece = board[nr * 8 + nf]
            if piece != ".":
                if piece in rooks:
                    return True
                break
            nf += df
            nr += dr
    return False


def has_legal_ep_capture(board, turn, ep):
    """True only when at least one en-passant capture is legal, including king safety."""
    if not isinstance(ep, int) or ep < 0 or ep >= 64:
        return False
    white = turn == "w"
    pawn = "P" if white else "p"
    captured_pawn = "p" if white else "P"
    captured_square = ep + 8 if white else ep - 8
    origin_row = ep // 8 + (1 if white else -1)
    if not 0 <= captured_square < 64 or board[captured_square] != captured_pawn:
        return False
    for origin_file in (ep % 8 - 1, ep % 8 + 1):
        if not 0 <= origin_file < 8 or not 0 <= origin_row < 8:
            continue
        origin = origin_row * 8 + origin_file
        if board[origin] != pawn:
            continue
        candidate = list(board)
        candidate[origin] = "."
        candidate[captured_square] = "."
        candidate[ep] = pawn
        try:
            king_square = candidate.index("K" if white else "k")
        except ValueError:
            continue
        if not _board_square_attacked(candidate, king_square, not white):
            return True
    return False


def compute_zobrist(board, turn, castling, ep):
    h = 0
    for i, p in enumerate(board):
        if p != ".":
            h ^= Z_PIECE[PIECE_IDX[p]][i]
    if turn == "b":
        h ^= Z_TURN
    for c in castling:
        h ^= Z_CASTLE[c]
    if has_legal_ep_capture(board, turn, ep):
        h ^= Z_EP[ep % 8]
    return h
