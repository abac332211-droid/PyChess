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
        try:
            if self.reader is not None:
                self.reader.close()
            if path and path.lower() != "<empty>":
                self.reader = chess.syzygy.open_tablebase(path)
                self.path = path
                print(f"info string Syzygy loaded: {path}", file=sys.stderr)
                return True
            self.reader = None
            self.path = None
            return True
        except Exception as e:
            print(f"info string Syzygy failed: {e}", file=sys.stderr)
            self.reader = None
            self.path = None
            return False

    def probe_wdl_leaf(self, pos):
        if self.reader is None or pos.castling or pos.halfmove != 0 or not SYZYGY_AVAILABLE:
            return None
        n = sum(1 for p in pos.board if p != ".")
        if n > self.max_pieces:
            return None
        if n <= 2:
            return 0
        try:
            b = chess.Board(pos.to_fen())
            wdl = self.reader.probe_wdl(b)
            if wdl == 2:
                dtz = None
                try:
                    dtz = self.reader.probe_dtz(b)
                except Exception:
                    pass
                mag = abs(dtz) if (dtz is not None and dtz > 0) else 500
                return MATE_THRESHOLD - mag
            if wdl == -2:
                dtz = None
                try:
                    dtz = self.reader.probe_dtz(b)
                except Exception:
                    pass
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

        best_move, best_score = None, -INF
        for uci_mv in list(board.legal_moves):
            if stop_check is not None and stop_check():
                return None, None
            m = uci_to_move(pos, uci_mv.uci())
            if m is None:
                return None, None
            board.push(uci_mv)
            if board.is_checkmate():
                board.pop()
                return m, MATE - 1
            try:
                wdl_opp = self.reader.probe_wdl(board)
            except Exception:
                board.pop()
                return None, None
            wdl_us = -wdl_opp
            dtz_opp = None
            if wdl_us in (2, -2):
                try:
                    dtz_opp = self.reader.probe_dtz(board)
                except Exception:
                    board.pop()
                    return None, None
                if (wdl_opp == -2 and (dtz_opp is None or dtz_opp >= 0)) or (wdl_opp == 2 and (dtz_opp is None or dtz_opp <= 0)):
                    board.pop()
                    return None, None
            board.pop()

            undo = pos.make_move(m)
            is_draw = pos.is_threefold() or pos.halfmove >= 100 or pos.is_insufficient_material()
            hm_after = pos.halfmove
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
