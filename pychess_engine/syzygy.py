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
        # python-chess documents probe_wdl() for positions immediately after
        # a zeroing move (capture or pawn move). A root shortcut must compare
        # every legal move, so decline the shortcut if even one move is quiet.
        # The regular search then handles the mixed set without invalid probes.
        if any(not board.is_zeroing(move) for move in legal_moves):
            return None, None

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
                if board.is_checkmate():
                    return m, MATE - 1
                try:
                    wdl_opp = self.reader.probe_wdl(board)
                except Exception:
                    return None, None
                if stop_check is not None and stop_check():
                    return None, None
                wdl_us = -wdl_opp
                dtz_opp = None
                if wdl_us in (2, -2):
                    try:
                        dtz_opp = self.reader.probe_dtz(board)
                    except Exception:
                        return None, None
                    if stop_check is not None and stop_check():
                        return None, None
                    if (wdl_opp == -2 and (dtz_opp is None or dtz_opp >= 0)) or (wdl_opp == 2 and (dtz_opp is None or dtz_opp <= 0)):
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

            if is_draw:
                sc = 0
            elif wdl_us == 2:
                total_hm = hm_after + abs(dtz_opp)
                if total_hm > 100:
                    sc = 0
                elif total_hm >= 99:
                    return None, None
                else:
                    sc = MATE_THRESHOLD - abs(dtz_opp)
            elif wdl_us == -2:
                total_hm = hm_after + abs(dtz_opp)
                if total_hm > 100:
                    sc = 0
                elif total_hm >= 99:
                    return None, None
                else:
                    sc = -(MATE_THRESHOLD - abs(dtz_opp))
            else:
                sc = 0

            if sc > best_score:
                best_score, best_move = sc, m
        return best_move, best_score
