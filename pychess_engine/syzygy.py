import sys
from .constants import INF, MATE, MATE_THRESHOLD
from .position import uci_to_move

try:
    import chess
    import chess.syzygy
    SYZYGY_AVAILABLE = True
except ImportError:
    chess = None
    SYZYGY_AVAILABLE = False


class SyzygyManager:
    def __init__(self, max_pieces=5):
        self.path = None
        self.reader = None
        self.max_pieces = max_pieces

    def set_path(self, path):
        if not SYZYGY_AVAILABLE:
            print("info string Syzygy: python-chess not available", file=sys.stderr)
            return False
        if path is not None and not isinstance(path, str):
            print("info string Syzygy failed: path must be a string", file=sys.stderr)
            return False

        requested_path = path if path and path.lower() != "<empty>" else None
        if requested_path is None:
            old_reader = self.reader
            self.reader = None
            self.path = None
            if old_reader is not None:
                try:
                    old_reader.close()
                except Exception as exc:
                    print(f"info string Syzygy close failed: {exc}", file=sys.stderr)
                    return False
            return True

        # Open the replacement before touching the live reader. A typo or
        # transient filesystem error must not disable a working tablebase.
        try:
            new_reader = chess.syzygy.open_tablebase(requested_path)
        except Exception as exc:
            print(f"info string Syzygy failed: {exc}", file=sys.stderr)
            return False

        old_reader = self.reader
        self.reader = new_reader
        self.path = requested_path
        if old_reader is not None:
            try:
                old_reader.close()
            except Exception as exc:
                # The new reader is already active; report cleanup trouble
                # without rolling back a successfully opened replacement.
                print(f"info string previous Syzygy reader close failed: {exc}", file=sys.stderr)
        print(f"info string Syzygy loaded: {requested_path}", file=sys.stderr)
        return True

    def probe_wdl_leaf(self, pos, stop_check=None):
        if self.reader is None or pos.castling or pos.halfmove != 0 or not SYZYGY_AVAILABLE:
            return None
        if stop_check is not None and stop_check():
            return None
        n = sum(1 for p in pos.board if p != ".")
        if n > self.max_pieces:
            return None
        if n <= 2:
            return 0
        try:
            b = chess.Board(pos.to_fen())
            wdl = self.reader.probe_wdl(b)
            # Tablebase I/O can block. Re-check cancellation before issuing a
            # second (potentially slower) DTZ probe or publishing a score.
            if stop_check is not None and stop_check():
                return None
            if wdl == 2:
                dtz = None
                try:
                    dtz = self.reader.probe_dtz(b)
                except Exception:
                    pass
                if stop_check is not None and stop_check():
                    return None
                mag = abs(dtz) if (dtz is not None and dtz > 0) else 500
                return MATE_THRESHOLD - mag
            if wdl == -2:
                dtz = None
                try:
                    dtz = self.reader.probe_dtz(b)
                except Exception:
                    pass
                if stop_check is not None and stop_check():
                    return None
                mag = abs(dtz) if (dtz is not None and dtz < 0) else 500
                return -(MATE_THRESHOLD - mag)
            return 0
        except Exception:
            return None

    def probe_root(self, pos, stop_check=None):
        if self.reader is None or pos.castling or not SYZYGY_AVAILABLE:
            return None, None
        n = sum(1 for p in pos.board if p != ".")
        if n < 3 or n > self.max_pieces:
            return None, None
        try:
            board = chess.Board(pos.to_fen())
        except Exception:
            return None, None

        legal_moves = list(board.legal_moves)
        if not legal_moves:
            return None, None
        # Check immediate mates before tablebase I/O. A mate in one is exact
        # even if a table file is unavailable for another legal move.
        for uci_mv in legal_moves:
            if stop_check is not None and stop_check():
                return None, None
            m = uci_to_move(pos, uci_mv.uci())
            if m is None:
                return None, None
            board.push(uci_mv)
            try:
                is_mate = board.is_checkmate()
            finally:
                board.pop()
            if is_mate:
                return m, MATE - 1

        best_move, best_score = None, -INF
        for uci_mv in legal_moves:
            if stop_check is not None and stop_check():
                return None, None
            m = uci_to_move(pos, uci_mv.uci())
            if m is None:
                return None, None
            board.push(uci_mv)
            try:
                if stop_check is not None and stop_check():
                    return None, None
                # probe_wdl() is only defined for positions reached directly
                # after a capture or pawn move. probe_dtz() computes the
                # WDL/DTZ result for quiet successors too, so use it directly
                # and infer the sign from the signed DTZ value.
                try:
                    dtz_opp = self.reader.probe_dtz(board)
                except Exception:
                    return None, None
                if isinstance(dtz_opp, bool) or not isinstance(dtz_opp, int):
                    return None, None
                if stop_check is not None and stop_check():
                    return None, None
            finally:
                # Keep the python-chess board balanced on cancellation, probe
                # failure and every early return.
                board.pop()

            undo = pos.make_move(m)
            try:
                is_draw = pos.is_threefold() or pos.halfmove >= 100 or pos.is_insufficient_material()
                hm_after = pos.halfmove
            finally:
                pos.unmake_move(m, undo)

            if is_draw or dtz_opp == 0:
                sc = 0
            else:
                total_hm = hm_after + abs(dtz_opp)
                if total_hm > 100:
                    sc = 0
                elif total_hm >= 99:
                    # DTZ values may be rounded by one ply; let normal search
                    # resolve positions close to the automatic 50-move limit.
                    return None, None
                elif dtz_opp < 0:
                    # The opponent to move is losing, hence the root side wins.
                    sc = MATE_THRESHOLD - abs(dtz_opp)
                else:
                    sc = -(MATE_THRESHOLD - abs(dtz_opp))

            if sc > best_score:
                best_score, best_move = sc, m
        return best_move, best_score
