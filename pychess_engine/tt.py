from array import array
from .constants import MATE_THRESHOLD

TT_EXACT, TT_LOWER, TT_UPPER = 0, 1, 2
_PROMO_MAP = {None: 0, "N": 1, "B": 2, "R": 3, "Q": 4, "n": 5, "b": 6, "r": 7, "q": 8}
_PROMO_REV = [None, "N", "B", "R", "Q", "n", "b", "r", "q"]
ENTRY_BYTES = (
    array("Q").itemsize
    + array("i").itemsize * 2
    + array("h").itemsize
    + array("b").itemsize
)


def encode_move(m):
    return -1 if m is None else (m[0] * 64 + m[1]) * 9 + _PROMO_MAP[m[2]]


def decode_move(v):
    if v < 0:
        return None
    pv = v % 9
    v //= 9
    return (v // 64, v % 64, _PROMO_REV[pv])


class TranspositionTable:
    def __init__(self, mb=32):
        self.size = 0
        self.mask = 0
        self.hash = array("Q")
        self.move = array("i")
        self.score = array("i")
        self.depth = array("h")
        self.flag = array("b")
        self.resize(mb)

    def resize(self, mb):
        mb = max(1, int(mb))
        n = 1024
        while (n * 2) * ENTRY_BYTES <= mb * 1024 * 1024:
            n *= 2
        # تحرير المصفوفات القديمة أولًا لتجنب مضاعفة الذروة في الذاكرة
        self.hash = array("Q")
        self.move = array("i")
        self.score = array("i")
        self.depth = array("h")
        self.flag = array("b")

        self.size = n
        self.mask = n - 1
        self.hash = array("Q", bytes(array("Q").itemsize * n))
        self.move = array("i", [-1]) * n
        self.score = array("i", bytes(array("i").itemsize * n))
        self.depth = array("h", bytes(array("h").itemsize * n))
        self.flag = array("b", bytes(array("b").itemsize * n))
        return (n * ENTRY_BYTES) / (1024.0 * 1024.0), n

    def clear(self):
        n = self.size
        self.hash[:] = array("Q", bytes(array("Q").itemsize * n))
        self.move[:] = array("i", [-1]) * n
        self.score[:] = array("i", bytes(array("i").itemsize * n))
        self.depth[:] = array("h", bytes(array("h").itemsize * n))
        self.flag[:] = array("b", bytes(array("b").itemsize * n))

    def probe(self, h, depth, alpha, beta, ply):
        idx = h & self.mask
        if self.hash[idx] != h:
            return None, None
        move = decode_move(self.move[idx])
        if self.depth[idx] < depth:
            return None, move
        score = self.score[idx]
        if score > MATE_THRESHOLD:
            score -= ply
        elif score < -MATE_THRESHOLD:
            score += ply
        flag = self.flag[idx]
        if flag == TT_EXACT:
            return score, move
        if flag == TT_LOWER and score >= beta:
            return score, move
        if flag == TT_UPPER and score <= alpha:
            return score, move
        return None, move

    def store(self, h, depth, score, flag, move, ply):
        if score > MATE_THRESHOLD:
            score += ply
        elif score < -MATE_THRESHOLD:
            score -= ply
        idx = h & self.mask
        if self.hash[idx] == h and self.depth[idx] > depth:
            return
        self.hash[idx] = h
        self.depth[idx] = min(depth, 32000)
        self.score[idx] = score
        self.flag[idx] = flag
        self.move[idx] = encode_move(move)

    def get_move(self, h):
        idx = h & self.mask
        if self.hash[idx] != h:
            return None
        return decode_move(self.move[idx])
