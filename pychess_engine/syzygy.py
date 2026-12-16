import sys
from .constants import (
    INF, MATE, MATE_THRESHOLD, TABLEBASE_WIN_SCORE, MAX_STATIC_EVAL_CP,
)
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
                dtz = self.reader.probe_dtz(b)
                if stop_check is not None and stop_check():
                    return None
                if dtz is None or dtz <= 0:
                    return None
                score = TABLEBASE_WIN_SCORE - abs(int(dtz))
                return score if score > MAX_STATIC_EVAL_CP else None
            if wdl == -2:
                dtz = self.reader.probe_dtz(b)
                if stop_check is not None and stop_check():
                    return None
                if dtz is None or dtz >= 0:
                    return None
                score = TABLEBASE_WIN_SCORE - abs(int(dtz))
                return -score if score > MAX_STATIC_EVAL_CP else None
            return 0
        except Exception:
            return None

    def probe_root(self, pos, stop_check=None):
        """Choose a root move using DTZ50'' only.

        python-chess documents probe_wdl() for positions immediately after a
        pawn move or capture (halfmove clock zero). A root move may be quiet,
        so root candidates are probed through the public probe_dtz() API,
        which computes the rule-50-aware DTZ result itself.
        """
        if self.reader is None or pos.castling or not SYZYGY_AVAILABLE:
            return None, None
        piece_count = sum(1 for piece in pos.board if piece != ".")
        if piece_count < 3 or piece_count > self.max_pieces:
            return None, None
        # Automatic endings and current/announced claims belong to the
        # game-controller layer. Do not let a tablebase score override them.
        if pos.automatic_draw_status() is not None or pos.draw_claim_options():
            return None, None
        try:
            board = chess.Board(pos.to_fen())
        except Exception:
            return None, None

        best_move, best_score = None, -INF
        for chess_move in list(board.legal_moves):
            if stop_check is not None and stop_check():
                return None, None
            move = uci_to_move(pos, chess_move.uci())
            if move is None:
                return None, None
            board.push(chess_move)
            try:
                if stop_check is not None and stop_check():
                    return None, None
                if board.is_checkmate():
                    score = MATE - 1
                elif board.is_stalemate():
                    score = 0
                else:
                    undo = pos.make_move(move)
                    try:
                        automatic = pos.automatic_draw_status()
                        # Includes a claim by announcing a legal move (e.g.
                        # the child has halfmove_clock == 99 and may announce
                        # a quiet reply to reach 100).
                        claimable_after_move = bool(pos.draw_claim_options())
                    finally:
                        pos.unmake_move(move, undo)

                    if automatic is not None:
                        score = 0
                    else:
                        # probe_dtz is the correct public entry point for quiet
                        # positions. It uses the .rtbw + .rtbz data internally.
                        dtz = self.reader.probe_dtz(board)
                        if stop_check is not None and stop_check():
                            return None, None
                        distance = abs(int(dtz))
                        # The root candidate has already been pushed onto board:
                        # its halfmove_clock is the child clock from which DTZ is
                        # measured. Equality is safe because the final zeroing
                        # move resets the clock before a claim can be made.
                        if dtz == 0 or distance > 100 or board.halfmove_clock + distance > 100:
                            score = 0
                        elif dtz < 0:
                            # Child side to move loses, therefore root wins.
                            # This is a tablebase WDL score, not a mate distance.
                            score = TABLEBASE_WIN_SCORE - distance
                        else:
                            score = -(TABLEBASE_WIN_SCORE - distance)

                        # A claim belongs to the child side and is optional:
                        # the child will take it only when continuing is worse.
                        # Therefore it caps the root's score at zero; it must
                        # not turn a tablebase loss for the root into a draw.
                        if claimable_after_move:
                            score = min(score, 0)
            except Exception:
                return None, None
            finally:
                board.pop()

            if score > best_score:
                best_score, best_move = score, move
        return best_move, best_score
