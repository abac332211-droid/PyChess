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
                return MATE_THRESHOLD - (abs(dtz) if dtz is not None else 500)
            if wdl == -2:
                dtz = None
                try:
                    dtz = self.reader.probe_dtz(b)
                except Exception:
                    pass
                return -(MATE_THRESHOLD - (abs(dtz) if dtz is not None else 500))
            return 0
        except Exception:
            return None

    def probe_root(self, pos):
        if self.reader is None or pos.castling or not SYZYGY_AVAILABLE:
            return None, None
        n = sum(1 for p in pos.board if p != ".")
        if n < 3 or n > self.max_pieces:
            return None, None

        try:
            board = chess.Board(pos.to_fen())
        except Exception:
            return None, None

        best_move = None
        best_score = -INF
        for uci_mv in list(board.legal_moves):
            m = uci_to_move(pos, uci_mv.uci())
            if m is None:
                return None, None
            board.push(uci_mv)
            # أولوية الكش مات تسبق قاعدة الـ 50 نقلة
            if board.is_checkmate():
                board.pop()
                sc = MATE - 1
                if sc > best_score:
                    best_score = sc
                    best_move = m
                continue
            try:
                wdl_opp = self.reader.probe_wdl(board)
                try:
                    dtz_opp = self.reader.probe_dtz(board)
                except Exception:
                    dtz_opp = None
            except Exception:
                board.pop()
                return None, None
            board.pop()

            undo = pos.make_move(m)
            is_draw = pos.is_threefold() or pos.halfmove >= 100 or pos.is_insufficient_material()
            hm_after = pos.halfmove
            pos.unmake_move(m, undo)

            wdl_us = -wdl_opp
            if is_draw:
                sc = 0
            elif wdl_us == 2:
                if dtz_opp is not None and hm_after + abs(dtz_opp) > 100:
                    sc = 0
                else:
                    sc = MATE_THRESHOLD - (abs(dtz_opp) if dtz_opp is not None else 500)
            elif wdl_us == -2:
                if dtz_opp is not None and hm_after + abs(dtz_opp) > 100:
                    sc = 0
                else:
                    sc = -(MATE_THRESHOLD - (abs(dtz_opp) if dtz_opp is not None else 500))
            else:
                sc = 0

            if sc > best_score:
                best_score = sc
                best_move = m

        return best_move, best_score
