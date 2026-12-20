from array import array
from .constants import MATE_THRESHOLD

TT_EXACT, TT_LOWER, TT_UPPER = 0, 1, 2
# The low two bits retain the bound; bit 2 records move provenance.
_TT_FLAG_MASK = 0b11
_TT_PV_MOVE_VALID = 0b100
_PROMO_MAP = {None: 0, "N": 1, "B": 2, "R": 3, "Q": 4, "n": 5, "b": 6, "r": 7, "q": 8}
_PROMO_REV = [None, "N", "B", "R", "Q", "n", "b", "r", "q"]
ENTRY_BYTES = array("Q").itemsize + array("i").itemsize * 2 + array("h").itemsize + array("b").itemsize
MAX_HASH_MB = 4096


def encode_move(m):
    return -1 if m is None else (m[0] * 64 + m[1]) * 9 + _PROMO_MAP[m[2]]


def decode_move(v):
    if v < 0:
        return None
    pv = v % 9
    v //= 9
    return (v // 64, v % 64, _PROMO_REV[pv])


class TranspositionTable:
    # A fixed-size scratch buffer bounds clear()'s temporary allocation even
    # when the configured transposition table is several gigabytes.
    CLEAR_CHUNK_ENTRIES = 8192

    def __init__(self, mb=32):
        self.size = 0
        self.mask = 0
        self.hash = array("Q")
        self.move = array("i")
        self.score = array("i")
        self.depth = array("h")
        self.flag = array("b")
        self.resize(mb)

    @staticmethod
    def _alloc_arrays(n):
        # Repeating one-element arrays avoids a second, equally large temporary
        # bytes object for every zero-filled backing array.
        return (
            array("Q", [0]) * n,
            array("i", [-1]) * n,
            array("i", [0]) * n,
            array("h", [0]) * n,
            array("b", [0]) * n,
        )

    def resize(self, mb):
        if isinstance(mb, bool) or not isinstance(mb, int):
            raise TypeError("Hash size must be an integer number of megabytes")
        mb = max(1, min(mb, MAX_HASH_MB))
        n = 1024
        while (n * 2) * ENTRY_BYTES <= mb * 1024 * 1024:
            n *= 2

        try:
            arrays = self._alloc_arrays(n)
        except MemoryError as requested_error:
            # Keep the current table untouched while trying the small emergency table.
            # If both allocations fail, the engine must retain a usable old TT.
            fallback_n = 1024
            if n == fallback_n:
                raise MemoryError(
                    f"TT allocation for {mb}MB failed; previous table "
                    f"({self.size} entries) preserved"
                ) from requested_error
            try:
                arrays = self._alloc_arrays(fallback_n)
            except MemoryError as fallback_error:
                raise MemoryError(
                    f"TT allocation for {mb}MB and the {fallback_n}-entry fallback "
                    f"both failed; previous table ({self.size} entries) preserved"
                ) from fallback_error
            n = fallback_n

        # Commit only after every backing array exists and has a matching length.
        self.hash, self.move, self.score, self.depth, self.flag = arrays
        self.size, self.mask = n, n - 1
        return (n * ENTRY_BYTES) / (1024.0 * 1024.0), n

    def _clear_array_chunked(self, target, value):
        """Fill one TT array using at most CLEAR_CHUNK_ENTRIES scratch slots."""
        chunk_entries = min(self.CLEAR_CHUNK_ENTRIES, len(target))
        if chunk_entries == 0:
            return 0
        fill_buffer = array(target.typecode, [value]) * chunk_entries
        for start in range(0, len(target), chunk_entries):
            count = min(chunk_entries, len(target) - start)
            if count == chunk_entries:
                target[start:start + count] = fill_buffer
            else:
                # Only the final partial slice is copied, and it is bounded by
                # the same fixed chunk size rather than by the full TT length.
                target[start:start + count] = fill_buffer[:count]
        return len(fill_buffer)

    def clear(self):
        self._clear_array_chunked(self.hash, 0)
        self._clear_array_chunked(self.move, -1)
        self._clear_array_chunked(self.score, 0)
        self._clear_array_chunked(self.depth, 0)
        self._clear_array_chunked(self.flag, 0)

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
        flag = self.flag[idx] & _TT_FLAG_MASK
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
        same_key = self.hash[idx] == h
        if same_key and self.depth[idx] > depth:
            return

        # A same-position score-only refresh may keep the old move as an
        # ordering hint, but that move is no longer provenance for the new
        # score/PV. A different key must never inherit the colliding slot's move.
        if move is None:
            if not same_key:
                self.move[idx] = -1
            stored_flag = flag
        else:
            self.move[idx] = encode_move(move)
            stored_flag = flag | _TT_PV_MOVE_VALID

        self.hash[idx] = h
        self.depth[idx] = min(depth, 32000)
        self.score[idx] = score
        self.flag[idx] = stored_flag

    def get_move(self, h):
        idx = h & self.mask
        return None if self.hash[idx] != h else decode_move(self.move[idx])

    def get_pv_move(self, h, required_depth=0):
        """Return only a move proven by this exact, sufficiently deep TT entry."""
        idx = h & self.mask
        if self.hash[idx] != h or self.depth[idx] < required_depth:
            return None
        stored_flag = self.flag[idx]
        if not (stored_flag & _TT_PV_MOVE_VALID):
            return None
        if (stored_flag & _TT_FLAG_MASK) != TT_EXACT:
            return None
        return decode_move(self.move[idx])
