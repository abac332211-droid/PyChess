from dataclasses import dataclass
import sys
import threading
import time

from . import eval as eval_mod
from .constants import INF, MATE, MATE_THRESHOLD, MAX_PLY, HISTORY_CAP, Z_TURN, Z_EP
from .position import move_to_uci
from .tt import TT_EXACT, TT_LOWER, TT_UPPER


@dataclass
class SearchConfig:
    use_tt: bool = True
    use_quiesce: bool = True
    use_null_move: bool = True
    use_lmr: bool = True
    use_pvs: bool = True
    use_aspiration: bool = True
    use_killers_history: bool = True


def minimax_reference(pos, depth, ply=0):
    in_check = pos.in_check()
    if depth <= 0:
        if not pos.has_legal_move():
            return -MATE + ply if in_check else 0
        if pos.is_insufficient_material() or pos.halfmove >= 150:
            return 0
        if ply > 0 and (pos.halfmove >= 100 or pos.is_search_repetition(ply)):
            return 0
        return pos.evaluate()
    moves = pos.legal_moves()
    if not moves:
        return -MATE + ply if in_check else 0
    if pos.is_insufficient_material() or pos.halfmove >= 150:
        return 0
    if ply > 0 and (pos.halfmove >= 100 or pos.is_search_repetition(ply)):
        return 0
    best = -INF
    for m in moves:
        undo = pos.make_move(m)
        val = -minimax_reference(pos, depth - 1, ply + 1)
        pos.unmake_move(m, undo)
        if val > best:
            best = val
    return best


class Searcher:
    def __init__(self, pos, tt, movetime=2.0, node_limit=None, multipv=1, syzygy=None,
                 config=None, searchmoves=None, mate_limit=None, is_ponder=False,
                 is_infinite=False, real_budget=None):
        self.pos = pos
        self.tt = tt
        self.syzygy = syzygy
        self.config = config if config is not None else SearchConfig()
        self.nodes = 0
        self.start = time.monotonic()
        self.limit = movetime
        self.node_limit = node_limit
        self.real_budget = real_budget
        self.searchmoves = set(searchmoves) if searchmoves is not None else None
        self.mate_limit = mate_limit if (mate_limit is not None and mate_limit > 0) else None
        self.is_ponder = is_ponder
        self.is_infinite = is_infinite

        self.stop = False
        self._abort = False
        self.superseded = False
        self.search_completed_event = threading.Event()
        self.ponder_hit_event = threading.Event()
        self.done_event = threading.Event()
        self.thread = None

        self.best = None
        self.multipv = max(1, multipv)
        self.killers = [[None, None] for _ in range(MAX_PLY + 2)]
        self.history = [[0] * 64 for _ in range(64)]
        self.root_excluded = set()
        self.prev_score = 0
        self.last_completed_depth = 0
        self.last_completed_pvs = []

    def request_stop(self, superseded=False):
        if superseded:
            self.superseded = True
        self._abort = True
        self.ponder_hit_event.set()

    def _tick(self):
        self.nodes += 1
        if self._abort:
            self.stop = True
            return
        if self.node_limit is not None and self.nodes >= self.node_limit:
            self.stop = True
            return
        if (self.nodes & 1023) == 0 and time.monotonic() - self.start > self.limit:
            self.stop = True

    def _score_move(self, m, ply, tt_move):
        if m == tt_move:
            return 1000000
        vals = eval_mod.CURRENT_VALUES_MG
        b = self.pos.board
        frm, to, promo = m
        if promo:
            return 900000 + vals[promo.upper()]
        victim = b[to]
        if victim != "." and victim.upper() != "K":
            return 800000 + 100 * vals[victim.upper()] - vals[b[frm].upper()]
        if b[frm].upper() == "P" and to == self.pos.ep:
            return 800000 + 100 * vals["P"] - vals["P"]
        if self.config.use_killers_history and ply < len(self.killers):
            if m == self.killers[ply][0]:
                return 700000
            if m == self.killers[ply][1]:
                return 699000
        return self.history[frm][to] if self.config.use_killers_history else 0

    def _eval_best_evasion_leaf(self, evasions, ply):
        best = -INF
        for m in evasions:
            undo = self.pos.make_move(m)
            opp_in_check = self.pos.in_check()
            if not self.pos.has_legal_move():
                val = -(-MATE + ply + 1) if opp_in_check else 0
            elif self.pos.is_insufficient_material() or self.pos.halfmove >= 100 or self.pos.is_search_repetition(ply + 1):
                val = 0
            elif opp_in_check:
                val = 0
            else:
                val = -self.pos.evaluate()
            self.pos.unmake_move(m, undo)
            if val > best:
                best = val
        return best

    def quiesce(self, alpha, beta, ply):
        self._tick()
        if self.stop:
            return 0
        in_check = self.pos.in_check()
        if in_check:
            moves = self.pos.legal_moves()
            if not moves:
                return -MATE + ply
            if self.pos.is_insufficient_material() or self.pos.halfmove >= 150:
                return 0
            if ply > 0 and (self.pos.halfmove >= 100 or self.pos.is_search_repetition(ply)):
                return 0
            if ply >= MAX_PLY - 2:
                return self._eval_best_evasion_leaf(moves, ply)
        else:
            if not self.pos.has_legal_move():
                return 0
            if self.pos.is_insufficient_material() or self.pos.halfmove >= 150:
                return 0
            if ply > 0 and (self.pos.halfmove >= 100 or self.pos.is_search_repetition(ply)):
                return 0
            if ply >= MAX_PLY - 2:
                return self.pos.evaluate()
            stand = self.pos.evaluate()
            if stand >= beta:
                return beta
            if stand > alpha:
                alpha = stand
            moves = self.pos.legal_moves(True)
            if not moves:
                return alpha

        moves.sort(key=lambda m: self._score_move(m, ply, None), reverse=True)
        for m in moves:
            undo = self.pos.make_move(m)
            s = -self.quiesce(-beta, -alpha, ply + 1)
            self.pos.unmake_move(m, undo)
            if self.stop:
                return 0
            if s >= beta:
                return beta
            if s > alpha:
                alpha = s
        return alpha

    def _set_root_fallback_best(self, moves):
        cands = [m for m in moves if (self.searchmoves is None or m in self.searchmoves) and m not in self.root_excluded]
        if cands:
            self.best = cands[0]

    def negamax(self, depth, alpha, beta, ply, can_null=True):
        self._tick()
        if self.stop:
            return 0
        in_check = self.pos.in_check()
        if ply >= MAX_PLY - 2:
            return self.quiesce(alpha, beta, ply)
        if ply > 0:
            mdp = MATE - ply
            alpha = max(alpha, -mdp)
            beta = min(beta, mdp)
            if alpha >= beta:
                return alpha
        if depth <= 0:
            if self.config.use_quiesce:
                return self.quiesce(alpha, beta, ply)
            if not self.pos.has_legal_move():
                return -MATE + ply if in_check else 0
            if self.pos.is_insufficient_material() or self.pos.halfmove >= 150:
                return 0
            if ply > 0 and (self.pos.halfmove >= 100 or self.pos.is_search_repetition(ply)):
                return 0
            return self.pos.evaluate()
        if in_check and self.config.use_quiesce:
            depth += 1

        moves = self.pos.legal_moves()
        if not moves:
            return -MATE + ply if in_check else 0
        if self.pos.is_insufficient_material() or self.pos.halfmove >= 150:
            if ply == 0:
                self._set_root_fallback_best(moves)
            return 0
        if ply > 0 and (self.pos.halfmove >= 100 or self.pos.is_search_repetition(ply)):
            return 0

        if ply > 0 and self.syzygy is not None and self.pos.halfmove == 0:
            tb = self.syzygy.probe_wdl_leaf(self.pos)
            if tb is not None:
                return tb

        tt_score, tt_move = (None, None)
        if self.config.use_tt and not (ply == 0 and (self.searchmoves is not None or self.root_excluded)):
            tt_score, tt_move = self.tt.probe(self.pos.hash, depth, alpha, beta, ply)
            # عند الاقتراب من قاعدة الـ 50 نقلة نستخدم tt_move للترتيب فقط دون قطع بنتيجة مخزنة قديمة
            if ply > 0 and tt_score is not None and self.pos.halfmove < 90:
                return tt_score

        if (self.config.use_null_move and can_null and not in_check and depth >= 3 and ply > 0
                and abs(beta) < MATE_THRESHOLD and self.pos.has_null_move_material(self.pos.turn == "w")
                and self.pos.evaluate() >= beta):
            saved_t, saved_ep, saved_h = self.pos.turn, self.pos.ep, self.pos.hash
            saved_hm, saved_floor = self.pos.halfmove, self.pos.rep_floor
            flipped = saved_h ^ Z_TURN ^ (Z_EP[saved_ep % 8] if saved_ep >= 0 else 0)
            self.pos.turn = "b" if saved_t == "w" else "w"
            self.pos.ep = -1
            self.pos.halfmove = saved_hm + 1
            self.pos.hash = flipped
            self.pos.history.append(flipped)
            self.pos.rep_floor = len(self.pos.history) - 1
            s = -self.negamax(depth - 3, -beta, -beta + 1, ply + 1, False)
            self.pos.history.pop()
            self.pos.rep_floor = saved_floor
            self.pos.turn, self.pos.ep, self.pos.halfmove, self.pos.hash = saved_t, saved_ep, saved_hm, saved_h
            if self.stop:
                return 0
            if s >= beta:
                return beta

        if ply == 0:
            if self.searchmoves is not None:
                moves = [m for m in moves if m in self.searchmoves]
            if self.root_excluded:
                moves = [m for m in moves if m not in self.root_excluded]
            if not moves:
                return 0

        moves.sort(key=lambda m: self._score_move(m, ply, tt_move), reverse=True)
        best_score, best_move, orig_alpha = -INF, None, alpha
        for i, m in enumerate(moves):
            if ply == 0 and m in self.root_excluded:
                continue
            b = self.pos.board
            is_quiet = b[m[1]] == "." and m[2] is None and not (b[m[0]].upper() == "P" and m[1] == self.pos.ep)
            undo = self.pos.make_move(m)
            R = 1 + (i >= 8) if (self.config.use_lmr and depth >= 3 and i >= 3 and is_quiet and not in_check and m != tt_move) else 0
            first_root = ply == 0 and len(self.root_excluded) > 0 and best_move is None
            if not self.config.use_pvs or i == 0 or first_root:
                s = -self.negamax(depth - 1, -beta, -alpha, ply + 1)
            else:
                s = -self.negamax(depth - 1 - R, -alpha - 1, -alpha, ply + 1)
                if not self.stop and R > 0 and s > alpha:
                    s = -self.negamax(depth - 1, -alpha - 1, -alpha, ply + 1)
                if not self.stop and alpha < s < beta:
                    s = -self.negamax(depth - 1, -beta, -alpha, ply + 1)
            self.pos.unmake_move(m, undo)
            if self.stop:
                return 0
            if s > best_score:
                best_score, best_move = s, m
                if ply == 0:
                    self.best = m
            if s > alpha:
                alpha = s
            if alpha >= beta:
                if is_quiet and self.config.use_killers_history:
                    if self.killers[ply][0] != m:
                        self.killers[ply][1], self.killers[ply][0] = self.killers[ply][0], m
                    v = self.history[m[0]][m[1]] + depth * depth
                    if v > HISTORY_CAP:
                        for r in range(64):
                            for c in range(64):
                                self.history[r][c] >>= 1
                        v = depth * depth
                    self.history[m[0]][m[1]] = v
                break

        if self.config.use_tt and not (ply == 0 and (self.searchmoves is not None or self.root_excluded)):
            flag = TT_UPPER if best_score <= orig_alpha else (TT_LOWER if best_score >= beta else TT_EXACT)
            self.tt.store(self.pos.hash, depth, best_score, flag, best_move, ply)
        return best_score

    def extract_pv(self, max_len=20, first_move=None):
        pv, undos, seen = [], [], set()
        if first_move is not None:
            if first_move not in self.pos.legal_moves():
                return pv
            seen.add(self.pos.hash)
            pv.append(first_move)
            undos.append((first_move, self.pos.make_move(first_move)))
        while len(pv) < max_len:
            if self.pos.hash in seen:
                break
            seen.add(self.pos.hash)
            m = self.tt.get_move(self.pos.hash)
            if m is None or m not in self.pos.legal_moves():
                break
            pv.append(m)
            undos.append((m, self.pos.make_move(m)))
        while undos:
            m, undo = undos.pop()
            self.pos.unmake_move(m, undo)
        return pv

    def _aspiration(self, d):
        delta = 25
        a, b = max(-INF, self.prev_score - delta), min(INF, self.prev_score + delta)
        while True:
            score = self.negamax(d, a, b, 0)
            if self.stop:
                return score
            if score <= a:
                a = max(-INF, a - delta)
                delta *= 2
            elif score >= b:
                b = min(INF, b + delta)
                delta *= 2
            else:
                return score

    def _print_info(self, d, pvs):
        el = max(int((time.monotonic() - self.start) * 1000), 1)
        nps = self.nodes * 1000 // el
        for i, (score, pv) in enumerate(pvs):
            pv_str = " ".join(move_to_uci(m) for m in pv) if pv else ""
            mpv = f" multipv {i + 1}" if self.multipv > 1 else ""
            if abs(score) > MATE_THRESHOLD:
                n = (MATE - abs(score) + 1) // 2
                print(f"info depth {d}{mpv} score mate {n if score > 0 else -n} nodes {self.nodes} nps {nps} time {el} pv {pv_str}")
            else:
                print(f"info depth {d}{mpv} score cp {score} nodes {self.nodes} nps {nps} time {el} pv {pv_str}")
        sys.stdout.flush()

    def search_with_pv(self, max_depth=MAX_PLY, silent=False):
        max_depth = max(1, max_depth)
        if self.node_limit is not None and self.node_limit <= 0:
            legal = self.pos.legal_moves()
            fallback = legal[0] if legal else None
            return fallback, ([fallback] if fallback else [])

        legal_root = self.pos.legal_moves()
        if not legal_root:
            return None, []
        if self.searchmoves is not None:
            legal_root = [m for m in legal_root if m in self.searchmoves]
            if not legal_root:
                return None, []

        if self.syzygy is not None and self.multipv == 1 and self.searchmoves is None:
            tb_move, tb_score = self.syzygy.probe_root(self.pos, stop_check=lambda: self._abort)
            if tb_move is not None:
                if not silent:
                    if tb_score > MATE_THRESHOLD:
                        print(f"info depth 0 score mate {(MATE - tb_score + 1) // 2} pv {move_to_uci(tb_move)}")
                    elif tb_score < -MATE_THRESHOLD:
                        print(f"info depth 0 score mate -{(MATE + tb_score + 1) // 2} pv {move_to_uci(tb_move)}")
                    else:
                        print(f"info depth 0 score cp {tb_score} pv {move_to_uci(tb_move)}")
                    sys.stdout.flush()
                return tb_move, [tb_move]

        if self.mate_limit is not None:
            max_depth = min(max_depth, 2 * self.mate_limit)

        effective_mpv = min(self.multipv, len(legal_root))
        completed_best = None
        completed_pv = []
        completed_score = 0

        for d in range(1, max_depth + 1):
            iter_start = time.monotonic()
            pvs = []
            depth_complete = False

            if effective_mpv == 1:
                self.root_excluded = set()
                self.best = None
                score = (
                    self._aspiration(d)
                    if self.config.use_aspiration and d >= 4
                    else self.negamax(d, -INF, INF, 0)
                )
                if not self.stop and self.best is not None:
                    candidate = self.best
                    pv = (
                        self.extract_pv(first_move=candidate)
                        if self.config.use_tt else [candidate]
                    )
                    pvs = [(score, pv or [candidate])]
                    depth_complete = True
            else:
                self.root_excluded = set()
                first_moves = set()
                first_line_score = None
                try:
                    for pv_idx in range(effective_mpv):
                        if self.stop:
                            break
                        self.best = None
                        score = (
                            self._aspiration(d)
                            if self.config.use_aspiration and d >= 4 and pv_idx == 0
                            else self.negamax(d, -INF, INF, 0)
                        )
                        if self.stop or self.best is None:
                            break
                        first_move = self.best
                        if first_move not in legal_root or first_move in first_moves:
                            break
                        pv = (
                            self.extract_pv(first_move=first_move)
                            if self.config.use_tt else [first_move]
                        )
                        if not pv or pv[0] != first_move:
                            break
                        pvs.append((score, pv))
                        first_moves.add(first_move)
                        if pv_idx == 0:
                            first_line_score = score
                        self.root_excluded.add(first_move)
                finally:
                    self.root_excluded = set()

                depth_complete = (
                    not self.stop
                    and len(pvs) == effective_mpv
                    and len(first_moves) == effective_mpv
                )
                if depth_complete:
                    pvs.sort(key=lambda item: item[0], reverse=True)

            if not depth_complete:
                # Never publish or retain a partially searched iteration.
                self.best = completed_best
                break

            # Promote only a complete, validated depth to the public best line.
            if not pvs or not pvs[0][1]:
                self.best = completed_best
                break
            completed_score, completed_pv = pvs[0]
            completed_best = completed_pv[0]
            self.best = completed_best
            self.prev_score = completed_score
            self.last_completed_depth = d
            self.last_completed_pvs = list(pvs)
            if not silent:
                self._print_info(d, pvs)

            if self.mate_limit is not None and completed_score > MATE_THRESHOLD:
                if (MATE - completed_score + 1) // 2 <= self.mate_limit:
                    break

            iter_time = time.monotonic() - iter_start
            if time.monotonic() - self.start + iter_time * 2 > self.limit:
                break

        # If no iteration completed, return a legal fallback without claiming it
        # came from a completed search depth.
        if completed_best is None:
            completed_best = legal_root[0]
            completed_pv = [completed_best]
        return completed_best, completed_pv

    def search(self, max_depth=MAX_PLY, silent=False):
        best, _ = self.search_with_pv(max_depth=max_depth, silent=silent)
        return best
