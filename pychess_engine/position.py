from .constants import (
    FILES, KNIGHT_DELTAS, KING_DELTAS, BISHOP_DIRS, ROOK_DIRS,
    START_FEN, PIECE_IDX, Z_PIECE, Z_TURN, Z_CASTLE, Z_EP, compute_zobrist,
    has_legal_ep_capture,
)
from . import eval as eval_mod


_REP_CONTEXT_SEED = 0x6A09E667F3BCC909
_REP_CONTEXT_MASK = (1 << 64) - 1


def repetition_context_step(context: int, position_hash: int) -> int:
    """Extend a rolling 64-bit signature with the next position hash."""
    value = (
        (context ^ (position_hash & _REP_CONTEXT_MASK)) * 0x100000001B3
    ) & _REP_CONTEXT_MASK
    value ^= value >> 32
    return value & _REP_CONTEXT_MASK


def repetition_context_reset(position_hash: int) -> int:
    """Start a new repetition signature at an irreversible boundary."""
    return repetition_context_step(_REP_CONTEXT_SEED, position_hash)


class Position:
    def __init__(self, fen=START_FEN, strict_fen=True):
        self.board = ["."] * 64
        self.turn = "w"
        self.castling = ""
        self.ep = -1
        self.halfmove = 0
        self.fullmove = 1
        self.hash = 0
        self.history = []
        self.rep_floor = 0
        self.rep_context = 0
        self._white_king_sq = None
        self._black_king_sq = None
        self.load_fen(fen, strict=strict_fen)

    def load_fen(self, fen, strict=True):
        if not isinstance(fen, str) or not fen.strip():
            raise ValueError("Empty FEN")
        parts = fen.split()
        if len(parts) < 2 or len(parts) > 6:
            raise ValueError(f"Invalid FEN field count: {len(parts)}")
        if strict and len(parts) != 6:
            raise ValueError(
                f"Strict FEN requires exactly 6 fields: got {len(parts)}"
            )
        rows = parts[0].split("/")
        if len(rows) != 8:
            raise ValueError("FEN board must have 8 ranks")

        board = ["."] * 64
        wk = bk = 0
        wk_sq = bk_sq = None
        for r, row in enumerate(rows):
            f = 0
            prev_digit = False
            for ch in row:
                if ch in "12345678":
                    if strict and prev_digit:
                        raise ValueError("Consecutive digits in FEN rank")
                    d = int(ch)
                    if d < 1 or d > 8:
                        raise ValueError(f"Invalid digit in FEN: {ch}")
                    f += d
                    prev_digit = True
                elif ch in PIECE_IDX:
                    if f >= 8:
                        raise ValueError("FEN rank overflow")
                    if ch in ("P", "p") and r in (0, 7):
                        raise ValueError("Pawn on back rank in FEN")
                    if ch == "K":
                        wk += 1
                        wk_sq = r * 8 + f
                    elif ch == "k":
                        bk += 1
                        bk_sq = r * 8 + f
                    board[r * 8 + f] = ch
                    f += 1
                    prev_digit = False
                else:
                    raise ValueError(f"Invalid piece char in FEN: {ch}")
            if f != 8:
                raise ValueError(f"FEN rank {8 - r} length != 8")
        if wk != 1 or bk != 1:
            raise ValueError(f"FEN must have 1 white king and 1 black king (got {wk}, {bk})")

        turn = parts[1]
        if turn not in ("w", "b"):
            raise ValueError(f"Invalid side to move: {turn}")

        cr_raw = parts[2] if len(parts) > 2 else "-"
        if cr_raw == "-":
            castling = ""
        else:
            if any(c not in "KQkq" for c in cr_raw) or len(set(cr_raw)) != len(cr_raw):
                raise ValueError(f"Invalid castling rights: {cr_raw}")
            castling = "".join(c for c in "KQkq" if c in cr_raw)
            if strict:
                if "K" in castling and (board[60] != "K" or board[63] != "R"):
                    raise ValueError("Invalid 'K' castling right")
                if "Q" in castling and (board[60] != "K" or board[56] != "R"):
                    raise ValueError("Invalid 'Q' castling right")
                if "k" in castling and (board[4] != "k" or board[7] != "r"):
                    raise ValueError("Invalid 'k' castling right")
                if "q" in castling and (board[4] != "k" or board[0] != "r"):
                    raise ValueError("Invalid 'q' castling right")

        ep_raw = parts[3] if len(parts) > 3 else "-"
        ep = -1
        if ep_raw != "-":
            if len(ep_raw) != 2 or ep_raw[0] not in FILES or ep_raw[1] not in ("3", "6"):
                raise ValueError(f"Invalid en passant square: {ep_raw}")
            ep = (8 - int(ep_raw[1])) * 8 + FILES.index(ep_raw[0])
            if strict:
                if turn == "w":
                    if ep_raw[1] != "6" or board[ep] != "." or board[ep - 8] != "." or board[ep + 8] != "p":
                        raise ValueError("Inconsistent en passant square for white")
                else:
                    if ep_raw[1] != "3" or board[ep] != "." or board[ep + 8] != "." or board[ep - 8] != "P":
                        raise ValueError("Inconsistent en passant square for black")

        if strict and any(
            not value.isascii() or not value.isdecimal()
            for value in parts[4:6]
        ):
            raise ValueError("Strict FEN counters must use ASCII decimal digits")

        try:
            halfmove = int(parts[4]) if len(parts) > 4 else 0
            fullmove = int(parts[5]) if len(parts) > 5 else 1
        except ValueError as exc:
            raise ValueError("Invalid halfmove/fullmove counter") from exc
        if halfmove < 0 or fullmove < 1:
            raise ValueError("Negative halfmove or fullmove < 1")
        if strict and ep != -1 and halfmove != 0:
            raise ValueError("En passant square requires halfmove == 0")

        prev = (
            self.board, self.turn, self.castling, self.ep, self.halfmove,
            self.fullmove, self.hash, self.history, self.rep_floor, self.rep_context,
            self._white_king_sq, self._black_king_sq,
        )
        self.board, self.turn, self.castling, self.ep = board, turn, castling, ep
        self.halfmove, self.fullmove = halfmove, fullmove
        self._white_king_sq, self._black_king_sq = wk_sq, bk_sq

        if strict:
            if abs(wk_sq % 8 - bk_sq % 8) <= 1 and abs(wk_sq // 8 - bk_sq // 8) <= 1:
                (
                    self.board, self.turn, self.castling, self.ep, self.halfmove,
                    self.fullmove, self.hash, self.history, self.rep_floor, self.rep_context,
                    self._white_king_sq, self._black_king_sq,
                ) = prev
                raise ValueError("Kings are adjacent in FEN")
            opp_king = bk_sq if turn == "w" else wk_sq
            if self.attacked(opp_king, turn == "w"):
                (
                    self.board, self.turn, self.castling, self.ep, self.halfmove,
                    self.fullmove, self.hash, self.history, self.rep_floor, self.rep_context,
                    self._white_king_sq, self._black_king_sq,
                ) = prev
                raise ValueError("Side not to move is in check")

        self.hash = compute_zobrist(self.board, self.turn, self.castling, self.ep)
        self.history = [self.hash]
        self.rep_floor = 0
        self.rep_context = repetition_context_reset(self.hash)

    def to_fen(self):
        rows = []
        for r in range(8):
            row, empty = "", 0
            for f in range(8):
                p = self.board[r * 8 + f]
                if p == ".":
                    empty += 1
                else:
                    if empty:
                        row += str(empty)
                        empty = 0
                    row += p
            if empty:
                row += str(empty)
            rows.append(row)
        fen = "/".join(rows) + " " + self.turn + " " + (self.castling if self.castling else "-") + " "
        fen += (FILES[self.ep % 8] + str(8 - self.ep // 8)) if self.ep >= 0 else "-"
        return f"{fen} {self.halfmove} {self.fullmove}"

    def find_king(self, is_white):
        piece = "K" if is_white else "k"
        square = self._white_king_sq if is_white else self._black_king_sq
        if square is not None and 0 <= square < 64 and self.board[square] == piece:
            return square

        # Preserve compatibility with callers that edit the public board list
        # directly: repair the cache only when its square is visibly stale.
        try:
            square = self.board.index(piece)
        except ValueError:
            square = None
        if is_white:
            self._white_king_sq = square
        else:
            self._black_king_sq = square
        return square

    def attacked(self, target, by_white):
        b = self.board
        tf, tr = target % 8, target // 8
        pr = tr + 1 if by_white else tr - 1
        pawn = "P" if by_white else "p"
        if 0 <= pr < 8:
            for df in (-1, 1):
                nf = tf + df
                if 0 <= nf < 8 and b[pr * 8 + nf] == pawn:
                    return True
        knight = "N" if by_white else "n"
        for df, dr in KNIGHT_DELTAS:
            nf, nr = tf + df, tr + dr
            if 0 <= nf < 8 and 0 <= nr < 8 and b[nr * 8 + nf] == knight:
                return True
        king = "K" if by_white else "k"
        for df, dr in KING_DELTAS:
            nf, nr = tf + df, tr + dr
            if 0 <= nf < 8 and 0 <= nr < 8 and b[nr * 8 + nf] == king:
                return True
        bishops = ("B", "Q") if by_white else ("b", "q")
        for df, dr in BISHOP_DIRS:
            nf, nr = tf + df, tr + dr
            while 0 <= nf < 8 and 0 <= nr < 8:
                p = b[nr * 8 + nf]
                if p != ".":
                    if p in bishops:
                        return True
                    break
                nf += df
                nr += dr
        rooks = ("R", "Q") if by_white else ("r", "q")
        for df, dr in ROOK_DIRS:
            nf, nr = tf + df, tr + dr
            while 0 <= nf < 8 and 0 <= nr < 8:
                p = b[nr * 8 + nf]
                if p != ".":
                    if p in rooks:
                        return True
                    break
                nf += df
                nr += dr
        return False

    def in_check(self):
        ks = self.find_king(self.turn == "w")
        return ks is not None and self.attacked(ks, self.turn != "w")

    def repetition_count(self):
        n = len(self.history)
        max_back = min(n - 1 - self.rep_floor, self.halfmove)
        cnt = 1
        for back in range(2, max_back + 1, 2):
            if self.history[-1 - back] == self.hash:
                cnt += 1
        return cnt

    def is_threefold(self):
        return self.repetition_count() >= 3

    def is_fivefold_repetition(self):
        return self.repetition_count() >= 5

    def has_draw_claim_option(self, legal_moves=None, assume_nonterminal=False):
        """Return whether a draw can be claimed now or by announcing a legal move.

        Search nodes pass their already generated legal move list and set
        assume_nonterminal=True after checking mate/stalemate and automatic
        draws. A cheap history precheck avoids simulating every move at ordinary
        nodes where no announced repetition is mathematically possible.
        """
        if not assume_nonterminal and self.automatic_draw_status() is not None:
            return False
        if self.is_threefold() or self.halfmove >= 100:
            return True

        max_back = min(
            max(0, len(self.history) - 1 - self.rep_floor),
            max(0, self.halfmove),
        )
        seen_hashes = set()
        announced_repetition_possible = False
        # The announced child has the opposite side to move. Its same-turn
        # ancestors are therefore at odd distances from the current position.
        for back in range(1, max_back + 1, 2):
            position_hash = self.history[-1 - back]
            if position_hash in seen_hashes:
                announced_repetition_possible = True
                break
            seen_hashes.add(position_hash)

        announced_fifty_possible = self.halfmove >= 99
        if not announced_fifty_possible and not announced_repetition_possible:
            return False

        moves = self.legal_moves() if legal_moves is None else legal_moves
        for move in moves:
            frm, to, _ = move
            piece = self.board[frm]
            # Pawn moves and captures zero the clock and reset the reversible
            # repetition window; neither can announce one of these claims.
            if piece.upper() == "P" or self.board[to] != ".":
                continue
            undo = self.make_move(move)
            try:
                # A move that immediately ends the game (mate/stalemate), or
                # reaches an automatic draw, cannot be used for a claim.
                if not self.has_legal_move():
                    continue
                if (
                    self.is_insufficient_material()
                    or self.is_fivefold_repetition()
                    or self.halfmove >= 150
                ):
                    continue
                if (
                    announced_fifty_possible and self.halfmove >= 100
                ) or (
                    announced_repetition_possible and self.is_threefold()
                ):
                    return True
            finally:
                self.unmake_move(move, undo)
        return False

    def draw_claim_options(self):
        """List draw claims available now or by announcing a specific legal move."""
        if self.automatic_draw_status() is not None:
            return []
        options = []
        if self.is_threefold():
            options.append({"claim": "threefold_repetition", "move": None})
        if self.halfmove >= 100:
            options.append({"claim": "fifty_moves", "move": None})
        for move in self.legal_moves():
            undo = self.make_move(move)
            try:
                if self.automatic_draw_status() is None:
                    if self.is_threefold():
                        options.append({"claim": "threefold_repetition", "move": move_to_uci(move)})
                    if self.halfmove >= 100:
                        options.append({"claim": "fifty_moves", "move": move_to_uci(move)})
            finally:
                self.unmake_move(move, undo)
        return options

    def can_claim_threefold(self):
        return any(option["claim"] == "threefold_repetition" for option in self.draw_claim_options())

    def can_claim_fifty_moves(self):
        return any(option["claim"] == "fifty_moves" for option in self.draw_claim_options())

    def is_seventyfive_moves(self):
        return self.halfmove >= 150

    def is_checkmate(self):
        return self.in_check() and not self.has_legal_move()

    def is_stalemate(self):
        return not self.in_check() and not self.has_legal_move()

    def automatic_draw_status(self):
        """Return a terminal result using the engine's currently recognized rules.

        The result "dead_position" is returned only when the bounded material
        patterns in is_insufficient_material match. That recognizer is
        deliberately incomplete: returning None does not prove that a FIDE
        dead position is live or that checkmate is possible. FIDE Article 5.2.2
        is broader and asks whether neither player can checkmate by any series
        of legal moves. Checkmate still takes precedence over the 75-move rule.
        """
        if self.is_checkmate():
            return "checkmate"
        if self.is_stalemate():
            return "stalemate"
        if self.is_insufficient_material():
            return "dead_position"
        if self.is_fivefold_repetition():
            return "fivefold_repetition"
        if self.is_seventyfive_moves():
            return "seventyfive_moves"
        return None

    def claimable_draws(self):
        return sorted({option["claim"] for option in self.draw_claim_options()})

    def is_search_repetition(self, ply):
        n = len(self.history)
        max_back = min(n - 1 - self.rep_floor, self.halfmove)
        cnt = 1
        for back in range(2, max_back + 1, 2):
            if self.history[-1 - back] == self.hash:
                if back <= ply:
                    return True
                cnt += 1
                if cnt >= 3:
                    return True
        return False

    def is_insufficient_material(self):
        """Recognize a bounded subset of dead positions from material alone.

        Returns True for kings only, a single bishop or knight against a bare
        king, and bishop-only positions where every bishop is confined to the
        same square colour. These are the material patterns implemented here;
        this is not a complete FIDE Article 5.2.2 dead-position solver.

        False means only that none of these patterns matched. It does not
        establish that a mating sequence exists, and must not be interpreted
        as proof that the position is not dead.
        """
        wn = bn = 0
        bishop_colors = []
        for i, piece in enumerate(self.board):
            if piece in (".", "K", "k"):
                continue
            kind = piece.upper()
            if kind in ("P", "R", "Q"):
                return False
            if piece == "N":
                wn += 1
            elif piece == "n":
                bn += 1
            elif kind == "B":
                bishop_colors.append((i // 8 + i % 8) & 1)
        total_minors = wn + bn + len(bishop_colors)
        if total_minors <= 1:
            return True
        # Bishops confined to a single square colour cannot force mate,
        # even when one side owns two or more same-colour bishops.
        if wn == 0 and bn == 0 and bishop_colors and len(set(bishop_colors)) == 1:
            return True
        return False

    def has_non_pawn_material(self, is_white):
        targets = ("N", "B", "R", "Q") if is_white else ("n", "b", "r", "q")
        return any(p in targets for p in self.board)

    def has_null_move_material(self, is_white):
        minors = 0
        heavy = ("R", "Q") if is_white else ("r", "q")
        minor = ("N", "B") if is_white else ("n", "b")
        for p in self.board:
            if p in heavy:
                return True
            if p in minor:
                minors += 1
                if minors >= 2:
                    return True
        return False

    def gen_pseudo_moves(self, captures_only=False):
        b, moves, white = self.board, [], (self.turn == "w")
        for i in range(64):
            p = b[i]
            if p == "." or p.isupper() != white:
                continue
            f, r = i % 8, i // 8
            u = p.upper()
            if u == "P":
                dirn = -1 if white else 1
                nr = r + dirn
                if 0 <= nr < 8:
                    for df in (-1, 1):
                        nf = f + df
                        if 0 <= nf < 8:
                            ni = nr * 8 + nf
                            t = b[ni]
                            if t != "." and t.isupper() != white:
                                if nr in (0, 7):
                                    for pr in "QRBN":
                                        moves.append((i, ni, pr if white else pr.lower()))
                                else:
                                    moves.append((i, ni, None))
                            elif ni == self.ep:
                                moves.append((i, ni, None))
                    if b[nr * 8 + f] == ".":
                        ni = nr * 8 + f
                        if nr in (0, 7):
                            for pr in "QRBN":
                                moves.append((i, ni, pr if white else pr.lower()))
                        elif not captures_only:
                            moves.append((i, ni, None))
                            if r == (6 if white else 1):
                                nr2 = r + 2 * dirn
                                if b[nr2 * 8 + f] == ".":
                                    moves.append((i, nr2 * 8 + f, None))
            elif u == "N":
                for df, dr in KNIGHT_DELTAS:
                    nf, nr = f + df, r + dr
                    if 0 <= nf < 8 and 0 <= nr < 8:
                        ni = nr * 8 + nf
                        t = b[ni]
                        if t == ".":
                            if not captures_only:
                                moves.append((i, ni, None))
                        elif t.isupper() != white:
                            moves.append((i, ni, None))
            elif u == "K":
                for df, dr in KING_DELTAS:
                    nf, nr = f + df, r + dr
                    if 0 <= nf < 8 and 0 <= nr < 8:
                        ni = nr * 8 + nf
                        t = b[ni]
                        if t == ".":
                            if not captures_only:
                                moves.append((i, ni, None))
                        elif t.isupper() != white:
                            moves.append((i, ni, None))
            else:
                dirs = BISHOP_DIRS if u == "B" else ROOK_DIRS if u == "R" else BISHOP_DIRS + ROOK_DIRS
                for df, dr in dirs:
                    nf, nr = f + df, r + dr
                    while 0 <= nf < 8 and 0 <= nr < 8:
                        ni = nr * 8 + nf
                        t = b[ni]
                        if t == ".":
                            if not captures_only:
                                moves.append((i, ni, None))
                        else:
                            if t.isupper() != white:
                                moves.append((i, ni, None))
                            break
                        nf += df
                        nr += dr

        if not captures_only:
            if white:
                if ("K" in self.castling and b[60] == "K" and b[63] == "R" and b[61] == "." and b[62] == "."
                        and not self.attacked(60, False) and not self.attacked(61, False) and not self.attacked(62, False)):
                    moves.append((60, 62, None))
                if ("Q" in self.castling and b[60] == "K" and b[56] == "R" and b[59] == "." and b[58] == "." and b[57] == "."
                        and not self.attacked(60, False) and not self.attacked(59, False) and not self.attacked(58, False)):
                    moves.append((60, 58, None))
            else:
                if ("k" in self.castling and b[4] == "k" and b[7] == "r" and b[5] == "." and b[6] == "."
                        and not self.attacked(4, True) and not self.attacked(5, True) and not self.attacked(6, True)):
                    moves.append((4, 6, None))
                if ("q" in self.castling and b[4] == "k" and b[0] == "r" and b[3] == "." and b[2] == "." and b[1] == "."
                        and not self.attacked(4, True) and not self.attacked(3, True) and not self.attacked(2, True)):
                    moves.append((4, 2, None))
        return moves

    def has_legal_move(self):
        w = self.turn == "w"
        for m in self.gen_pseudo_moves(False):
            undo = self.make_move(m)
            ks = self.find_king(w)
            bad = ks is not None and self.attacked(ks, not w)
            self.unmake_move(m, undo)
            if not bad:
                return True
        return False

    def legal_moves(self, captures_only=False):
        res = []
        w = self.turn == "w"
        for m in self.gen_pseudo_moves(captures_only):
            undo = self.make_move(m)
            ks = self.find_king(w)
            bad = ks is not None and self.attacked(ks, not w)
            self.unmake_move(m, undo)
            if not bad:
                res.append(m)
        return res

    def make_move(self, m):
        frm, to, promo = m
        b = self.board
        p = b[frm]
        captured = b[to]
        old_ep_hashed = has_legal_ep_capture(b, self.turn, self.ep)
        cap_sq = to
        if p.upper() == "P" and to == self.ep and captured == ".":
            cap_sq = to + (8 if p.isupper() else -8)
            captured = b[cap_sq]
            b[cap_sq] = "."

        old_hash = self.hash
        h = old_hash
        h ^= Z_PIECE[PIECE_IDX[p]][frm]
        if captured != ".":
            h ^= Z_PIECE[PIECE_IDX[captured]][cap_sq]
        result = promo if promo else p
        h ^= Z_PIECE[PIECE_IDX[result]][to]
        b[to] = result
        b[frm] = "."
        if p == "K":
            self._white_king_sq = to
        elif p == "k":
            self._black_king_sq = to

        if p.upper() == "K" and abs(to - frm) == 2:
            rf, rt = (frm + 3, frm + 1) if to > frm else (frm - 4, frm - 1)
            rook = b[rf]
            b[rt] = rook
            b[rf] = "."
            h ^= Z_PIECE[PIECE_IDX[rook]][rf] ^ Z_PIECE[PIECE_IDX[rook]][rt]

        undo = (
            frm, to, p, captured, cap_sq, self.castling, self.ep,
            self.halfmove, self.fullmove, self.turn, old_hash, self.rep_context,
        )

        cr = self.castling
        if p == "K":
            cr = cr.replace("K", "").replace("Q", "")
        elif p == "k":
            cr = cr.replace("k", "").replace("q", "")
        if frm == 63 or to == 63:
            cr = cr.replace("K", "")
        if frm == 56 or to == 56:
            cr = cr.replace("Q", "")
        if frm == 7 or to == 7:
            cr = cr.replace("k", "")
        if frm == 0 or to == 0:
            cr = cr.replace("q", "")

        for c in self.castling:
            h ^= Z_CASTLE[c]
        for c in cr:
            h ^= Z_CASTLE[c]
        self.castling = cr

        self.ep = -1
        if p.upper() == "P" and abs(to - frm) == 16:
            self.ep = (frm + to) // 2
        if old_ep_hashed:
            h ^= Z_EP[undo[6] % 8]

        self.halfmove = 0 if (p.upper() == "P" or captured != ".") else self.halfmove + 1
        if self.turn == "b":
            self.fullmove += 1
        self.turn = "b" if self.turn == "w" else "w"
        if has_legal_ep_capture(b, self.turn, self.ep):
            h ^= Z_EP[self.ep % 8]
        self.hash = h ^ Z_TURN
        self.history.append(self.hash)
        if self.halfmove == 0 or cr != undo[5]:
            self.rep_context = repetition_context_reset(self.hash)
        else:
            self.rep_context = repetition_context_step(undo[11], self.hash)
        return undo

    def unmake_move(self, m, undo):
        (
            frm, to, p, captured, cap_sq, old_cr, old_ep,
            old_hm, old_fm, old_turn, old_h, old_rep_context,
        ) = undo
        b = self.board
        b[frm] = p
        b[to] = "."
        if cap_sq != to:
            b[cap_sq] = captured
        elif captured != ".":
            b[to] = captured
        if p.upper() == "K" and abs(to - frm) == 2:
            rf, rt = (frm + 3, frm + 1) if to > frm else (frm - 4, frm - 1)
            b[rf] = b[rt]
            b[rt] = "."
        self.castling, self.ep, self.halfmove, self.fullmove, self.turn, self.hash = old_cr, old_ep, old_hm, old_fm, old_turn, old_h
        self.rep_context = old_rep_context
        if p == "K":
            self._white_king_sq = frm
        elif p == "k":
            self._black_king_sq = frm
        self.history.pop()

    def evaluate(self):
        return eval_mod.evaluate_position(self)


def clone_position(pos):
    p = Position.__new__(Position)
    p.board = pos.board[:]
    p.turn, p.castling, p.ep = pos.turn, pos.castling, pos.ep
    p.halfmove, p.fullmove = pos.halfmove, pos.fullmove
    p.hash, p.history, p.rep_floor = pos.hash, pos.history[:], pos.rep_floor
    p.rep_context = pos.rep_context
    p._white_king_sq = pos._white_king_sq
    p._black_king_sq = pos._black_king_sq
    return p


def move_to_uci(m):
    f, t, p = m
    s = FILES[f % 8] + str(8 - f // 8) + FILES[t % 8] + str(8 - t // 8)
    return s + p.lower() if p else s


def uci_to_move(pos, s):
    if not isinstance(s, str) or len(s) not in (4, 5):
        return None
    if s[0] not in FILES or s[2] not in FILES or s[1] not in "12345678" or s[3] not in "12345678":
        return None
    f = (8 - int(s[1])) * 8 + FILES.index(s[0])
    t = (8 - int(s[3])) * 8 + FILES.index(s[2])
    p = None
    if len(s) == 5:
        if s[4].lower() not in "qrbn":
            return None
        p = s[4].upper() if pos.turn == "w" else s[4].lower()
    for m in pos.legal_moves():
        if m == (f, t, p):
            return m
    return None
