from dataclasses import dataclass
import sys
import threading
import time

from . import eval as eval_mod
from .constants import INF, MATE, MATE_THRESHOLD, MAX_PLY, HISTORY_CAP, Z_TURN, Z_EP, Z_RULE50, has_legal_ep_capture
from .position import move_to_uci, repetition_context_reset
from .tt import TT_EXACT, TT_LOWER, TT_UPPER
from .see import static_exchange_eval


def _quiescence_moves(pos, legal_moves):
    """Reuse the already-validated legal list for captures and all promotions."""
    board, ep = pos.board, pos.ep
    return [
        move for move in legal_moves
        if board[move[1]] != "."
        or move[2] is not None
        or (board[move[0]].upper() == "P" and move[1] == ep)
    ]


def _quiescence_legal_moves(pos, in_check):
    """Return legal quiescence candidates and whether the node is terminal.

    A checked side needs every legal evasion. Otherwise only legal captures,
    en-passant captures and promotions can extend quiescence. If there are no
    such candidates, a short existence check still distinguishes a quiet
    position from stalemate without constructing every quiet legal move.
    """
    if in_check:
        moves = pos.legal_moves()
        return moves, not moves

    captures = pos.legal_moves(captures_only=True)
    if captures:
        return captures, False
    return [], not pos.has_legal_move()


def transposition_key(pos, ply=0):
    """Key TT scores by board, rule-50 clock, rolling history and relevant search ply."""
    rule50 = min(max(pos.halfmove, 0), len(Z_RULE50) - 1)
    max_back = min(
        max(0, len(pos.history) - 1 - pos.rep_floor),
        max(0, pos.halfmove),
    )
    search_boundary = min(max(int(ply), 0), max_back)
    ply_key = (search_boundary * 0x9E3779B97F4A7C15) & ((1 << 64) - 1)
    return pos.hash ^ Z_RULE50[rule50] ^ pos.rep_context ^ ply_key


@dataclass
class SearchConfig:
    use_tt: bool = True
    use_quiesce: bool = True
    use_null_move: bool = True
    use_lmr: bool = True
    use_pvs: bool = True
    use_aspiration: bool = True
    use_killers_history: bool = True
    # Experimental only: benchmark did not establish a time benefit over MVV-LVA.
    use_see_ordering: bool = False


def minimax_reference(pos, depth, ply=0):
    """Unpruned reference search with independent draw-claim rule handling."""
    in_check = pos.in_check()
    moves = pos.legal_moves()
    if not moves:
        return -MATE + ply if in_check else 0
    if pos.is_insufficient_material() or pos.halfmove >= 150 or pos.is_fivefold_repetition():
        return 0

    search_repetition = ply > 0 and pos.is_search_repetition(ply)
    claim_available = pos.has_draw_claim_option(
        moves, assume_nonterminal=True
    )
    if search_repetition and not claim_available:
        return 0

    if depth <= 0:
        value = pos.evaluate()
        return max(0, value) if claim_available else value

    best = 0 if claim_available else -INF
    for move in moves:
        undo = pos.make_move(move)
        value = -minimax_reference(pos, depth - 1, ply + 1)
        pos.unmake_move(move, undo)
        if value > best:
            best = value
    return best


class Searcher:
    def __init__(self, pos, tt, movetime=2.0, node_limit=None, multipv=1, syzygy=None,
                 config=None, searchmoves=None, mate_limit=None, is_ponder=False,
                 is_infinite=False, real_budget=None, output_stream=None):
        self.pos = pos
        self.tt = tt
        self.syzygy = syzygy
        self.config = config if config is not None else SearchConfig()
        self.nodes = 0
        self.start = time.monotonic()
        # Ponderhit changes the clock origin and budget as one logical value.
        # The search thread snapshots both under this lock in _tick().
        self.time_control_lock = threading.Lock()
        self.limit = movetime
        self.node_limit = node_limit
        self.real_budget = real_budget
        self.searchmoves = set(searchmoves) if searchmoves is not None else None
        self.mate_limit = mate_limit if (mate_limit is not None and mate_limit > 0) else None
        self.is_ponder = is_ponder
        self.is_infinite = is_infinite
        self.output_stream = output_stream

        self.stop = False
        self._abort = False
        self.superseded = False
        self.stop_reason: str | None = None
        self.stop_reason_lock = threading.Lock()
        self.search_returned = False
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

    def set_stop_reason(self, reason: str) -> str:
        allowed = {
            "node_limit", "time_limit", "external_stop",
            "natural_completion", "process_shutdown", "unknown",
        }
        if reason not in allowed:
            raise ValueError(f"Unsupported search stop reason: {reason!r}")
        with self.stop_reason_lock:
            if self.stop_reason is None:
                self.stop_reason = reason
            return self.stop_reason

    def finalize_stop_reason(self, fallback: str = "unknown") -> str:
        return self.set_stop_reason(fallback)

    def mark_search_returned(self) -> str:
        """Linearize normal search completion before the UCI worker publishes its event."""
        with self.stop_reason_lock:
            if self.stop_reason is None:
                self.stop_reason = "natural_completion"
            self.search_returned = True
            return self.stop_reason

    def request_stop(self, superseded=False, reason="external_stop"):
        allowed = {
            "node_limit", "time_limit", "external_stop",
            "natural_completion", "process_shutdown", "unknown",
        }
        if reason not in allowed:
            raise ValueError(f"Unsupported search stop reason: {reason!r}")
        with self.stop_reason_lock:
            if self.stop_reason is None and not self.search_returned:
                self.stop_reason = reason
            if superseded and not self.search_returned:
                self.superseded = True
            if not self.search_returned:
                self._abort = True
        self.ponder_hit_event.set()

    def on_ponderhit(self):
        """Atomically activate the real clock after a UCI ponderhit command."""
        with self.time_control_lock:
            if self.real_budget is not None:
                self.start = time.monotonic()
                self.limit = self.real_budget
                self.real_budget = None
        self.ponder_hit_event.set()

    def _time_control_snapshot(self):
        """Return a coherent clock origin/budget pair across ponderhit."""
        with self.time_control_lock:
            return self.start, self.limit

    def _tick(self):
        self.nodes += 1
        if self._abort:
            self.set_stop_reason("unknown")
            self.stop = True
            return
        # Deterministic simultaneous-limit precedence: node_limit wins over time_limit.
        if self.node_limit is not None and self.nodes >= self.node_limit:
            self.set_stop_reason("node_limit")
            self.stop = True
            return
        if (self.nodes & 1023) == 0:
            start, limit = self._time_control_snapshot()
            if time.monotonic() - start > limit:
                self.set_stop_reason("time_limit")
                self.stop = True

    def _draw_claim_state(self, ply, legal_moves=None, assume_nonterminal=False):
        """Return claim availability (including an announced move) and path repetition.

        A claimable draw is an option, not a forced result. A path-local
        repetition without an official threefold claim remains a cycle-breaking
        draw heuristic. Root claims are included in the score even though UCI
        cannot encode the claim itself as a bestmove.
        """
        search_repetition = ply > 0 and self.pos.is_search_repetition(ply)
        claim_available = self.pos.has_draw_claim_option(
            legal_moves,
            assume_nonterminal=assume_nonterminal or legal_moves is not None,
        )
        return claim_available, search_repetition

    def _score_move(self, m, ply, tt_move):
        if m == tt_move:
            return 1000000
        vals = eval_mod.CURRENT_VALUES_MG
        b = self.pos.board
        frm, to, promo = m
        if promo:
            return 900000 + vals[promo.upper()]
        victim = b[to]
        is_en_passant = b[frm].upper() == "P" and to == self.pos.ep and victim == "."
        if (victim != "." and victim.upper() != "K") or is_en_passant:
            victim_value = vals["P"] if is_en_passant else vals[victim.upper()]
            attacker_value = vals[b[frm].upper()]
            legacy_score = 800000 + 100 * victim_value - attacker_value
            # MVV-LVA already puts equal- and favorable-value captures high.
            # Run the more expensive legal swap-list only when the attacker is
            # more valuable than the victim, where hanging captures are the risk.
            if not self.config.use_see_ordering or attacker_value <= victim_value:
                return legacy_score
            exchange = static_exchange_eval(self.pos, m, vals)
            return (800000 + exchange) if exchange >= 0 else (600000 + exchange)
        if self.config.use_killers_history and ply < len(self.killers):
            if m == self.killers[ply][0]:
                return 700000
            if m == self.killers[ply][1]:
                return 699000
        return self.history[frm][to] if self.config.use_killers_history else 0

    def _eval_best_evasion_leaf(self, evasions, ply, claim_available=False):
        best = -INF
        for move in evasions:
            undo = self.pos.make_move(move)
            try:
                opp_in_check = self.pos.in_check()
                if not self.pos.has_legal_move():
                    val = -(-MATE + ply + 1) if opp_in_check else 0
                elif (
                    self.pos.is_insufficient_material()
                    or self.pos.is_fivefold_repetition()
                    or self.pos.halfmove >= 150
                    or self.pos.is_search_repetition(ply + 1)
                ):
                    val = 0
                elif opp_in_check:
                    # Do not statically evaluate a checked side at the ply cap.
                    val = 0
                elif self.pos.has_draw_claim_option(assume_nonterminal=True):
                    # The child may claim, but is not forced to. Compare its
                    # continuation score with the zero claim option from the
                    # child's perspective, then negate back to the parent.
                    val = -max(0, self.pos.evaluate())
                else:
                    val = -self.pos.evaluate()
            finally:
                self.pos.unmake_move(move, undo)
            if val > best:
                best = val
        return max(0, best) if claim_available else best

    def quiesce(self, alpha, beta, ply):
        self._tick()
        if self.stop:
            return 0
        in_check = self.pos.in_check()
        moves, no_legal_moves = _quiescence_legal_moves(self.pos, in_check)
        if no_legal_moves:
            return -MATE + ply if in_check else 0
        if (
            self.pos.is_insufficient_material()
            or self.pos.halfmove >= 150
            or self.pos.is_fivefold_repetition()
        ):
            return 0

        # Non-check nodes pass no candidate list. If a draw can only be claimed
        # by announcing a quiet move, has_draw_claim_option() generates the full
        # legal list itself after its cheap history precheck.
        claim_moves = moves if in_check else None
        claim_available, search_repetition = self._draw_claim_state(
            ply, claim_moves, assume_nonterminal=True
        )
        if search_repetition and not claim_available:
            return 0
        if claim_available:
            alpha = max(alpha, 0)
            if alpha >= beta:
                return alpha

        if in_check:
            if ply >= MAX_PLY - 2:
                return self._eval_best_evasion_leaf(moves, ply, claim_available)
        else:
            if ply >= MAX_PLY - 2:
                value = self.pos.evaluate()
                return max(0, value) if claim_available else value
            stand = self.pos.evaluate()
            if claim_available:
                stand = max(0, stand)
            if stand >= beta:
                return beta
            if stand > alpha:
                alpha = stand
            # The list is already capture-only here; this filter also retains
            # every promotion and en-passant candidate consistently.
            moves = _quiescence_moves(self.pos, moves)
            if not moves:
                return alpha

        moves.sort(key=lambda m: self._score_move(m, ply, None), reverse=True)
        for move in moves:
            undo = self.pos.make_move(move)
            try:
                score = -self.quiesce(-beta, -alpha, ply + 1)
            finally:
                self.pos.unmake_move(move, undo)
            if self.stop:
                return 0
            if score >= beta:
                return beta
            if score > alpha:
                alpha = score
        return alpha

    def _fallback_claim_move(self, moves):
        """Prefer a legal quiet move that preserves an announced draw claim."""
        if not moves:
            return None
        if self.pos.is_threefold() or self.pos.halfmove >= 100:
            return moves[0]
        for move in moves:
            frm, to, _promotion = move
            piece = self.pos.board[frm]
            if piece.upper() == "P" or self.pos.board[to] != ".":
                continue
            undo = self.pos.make_move(move)
            try:
                if (
                    self.pos.automatic_draw_status() is None
                    and self.pos.has_legal_move()
                    and (self.pos.is_threefold() or self.pos.halfmove >= 100)
                ):
                    return move
            finally:
                self.pos.unmake_move(move, undo)
        return moves[0]

    def _set_root_fallback_best(self, moves):
        cands = [m for m in moves if (self.searchmoves is None or m in self.searchmoves) and m not in self.root_excluded]
        if cands:
            self.best = self._fallback_claim_move(cands)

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
            moves = self.pos.legal_moves()
            if not moves:
                return -MATE + ply if in_check else 0
            if (
                self.pos.is_insufficient_material()
                or self.pos.halfmove >= 150
                or self.pos.is_fivefold_repetition()
            ):
                return 0
            claim_available, search_repetition = self._draw_claim_state(ply, moves)
            if search_repetition and not claim_available:
                return 0
            value = self.pos.evaluate()
            return max(0, value) if claim_available else value
        if in_check and self.config.use_quiesce:
            depth += 1

        moves = self.pos.legal_moves()
        if not moves:
            return -MATE + ply if in_check else 0
        if self.pos.is_insufficient_material() or self.pos.halfmove >= 150 or self.pos.is_fivefold_repetition():
            if ply == 0:
                self._set_root_fallback_best(moves)
            return 0
        # Determine draw rights from the complete legal move set before
        # restricting root candidates. In MultiPV, each later line is an
        # independent candidate evaluation: it must not inherit the root
        # claim's zero floor, but the claim itself remains available to the
        # game controller and is still checked against all legal moves.
        claim_available, search_repetition = self._draw_claim_state(ply, moves)
        if ply == 0:
            if self.searchmoves is not None:
                moves = [move for move in moves if move in self.searchmoves]
            if self.root_excluded:
                moves = [move for move in moves if move not in self.root_excluded]
            if not moves:
                return 0
            if self.searchmoves is not None or self.root_excluded:
                claim_available = False
        if search_repetition and not claim_available:
            return 0
        # A claim is an available score floor. Apply it before shortcuts such
        # as Null Move so a synthetic pass cannot return a score below a draw
        # that the real position can already claim.
        if claim_available:
            alpha = max(alpha, 0)
            if alpha >= beta:
                if ply == 0:
                    self._set_root_fallback_best(moves)
                return alpha

        if ply > 0 and self.syzygy is not None and self.pos.halfmove == 0:
            tb = self.syzygy.probe_wdl_leaf(self.pos, stop_check=lambda: self._abort)
            if self._abort:
                self.set_stop_reason("unknown")
                self.stop = True
                return 0
            if tb is not None:
                return max(0, tb) if claim_available else tb

        tt_score, tt_move = (None, None)
        if self.config.use_tt and not (ply == 0 and (self.searchmoves is not None or self.root_excluded)):
            tt_score, tt_move = self.tt.probe(transposition_key(self.pos, ply), depth, alpha, beta, ply)
            # عند الاقتراب من قاعدة الـ 50 نقلة نستخدم tt_move للترتيب فقط دون قطع بنتيجة مخزنة قديمة
            if ply > 0 and tt_score is not None and self.pos.halfmove < 90 and not claim_available:
                return tt_score

        if (self.config.use_null_move and can_null and not in_check and depth >= 3 and ply > 0
                and abs(beta) < MATE_THRESHOLD and self.pos.halfmove < 99
                and self.pos.has_null_move_material(self.pos.turn == "w")
                and self.pos.evaluate() >= beta):
            saved_t, saved_ep, saved_h = self.pos.turn, self.pos.ep, self.pos.hash
            saved_hm, saved_floor = self.pos.halfmove, self.pos.rep_floor
            saved_rep_context = self.pos.rep_context
            flipped = saved_h ^ Z_TURN ^ (
                Z_EP[saved_ep % 8]
                if saved_ep >= 0 and has_legal_ep_capture(self.pos.board, saved_t, saved_ep)
                else 0
            )
            self.pos.turn = "b" if saved_t == "w" else "w"
            self.pos.ep = -1
            self.pos.halfmove = saved_hm + 1
            self.pos.hash = flipped
            self.pos.rep_context = repetition_context_reset(flipped)
            self.pos.history.append(flipped)
            self.pos.rep_floor = len(self.pos.history)
            try:
                s = -self.negamax(depth - 3, -beta, -beta + 1, ply + 1, False)
            finally:
                self.pos.history.pop()
                self.pos.rep_floor = saved_floor
                self.pos.turn, self.pos.ep, self.pos.halfmove, self.pos.hash = saved_t, saved_ep, saved_hm, saved_h
                self.pos.rep_context = saved_rep_context
            if self.stop:
                return 0
            if s >= beta:
                return beta

        moves.sort(key=lambda m: self._score_move(m, ply, tt_move), reverse=True)
        orig_alpha = alpha
        best_score, best_move = (0 if claim_available else -INF), None
        # Root exclusions and searchmoves are filtered before indexing so LMR
        # reductions use the actual position in the remaining move list.
        for i, m in enumerate(moves):
            b = self.pos.board
            is_quiet = b[m[1]] == "." and m[2] is None and not (b[m[0]].upper() == "P" and m[1] == self.pos.ep)
            undo = self.pos.make_move(m)
            try:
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
            finally:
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

        # UCI cannot encode a draw claim. If the root claim is optimal and
        # no continuation scores above zero, retain a legal fallback move so
        # the completed neutral-depth info reaches the game controller. The
        # controller, not UCI, decides whether to accept the available claim.
        if ply == 0 and claim_available and best_move is None and moves:
            best_move = self._fallback_claim_move(moves)
            self.best = best_move

        if self.config.use_tt and not (ply == 0 and (self.searchmoves is not None or self.root_excluded)):
            flag = TT_UPPER if best_score <= orig_alpha else (TT_LOWER if best_score >= beta else TT_EXACT)
            self.tt.store(transposition_key(self.pos, ply), depth, best_score, flag, best_move, ply)
        return best_score

    def extract_pv(self, max_len=20, first_move=None, depth=None):
        pv, undos, seen = [], [], set()
        try:
            if first_move is not None:
                if first_move not in self.pos.legal_moves():
                    return pv
                seen.add(self.pos.hash)
                pv.append(first_move)
                undos.append((first_move, self.pos.make_move(first_move)))
            while len(pv) < max_len:
                if self.pos.automatic_draw_status() is not None:
                    break
                if self.pos.hash in seen:
                    break
                required_depth = 0 if depth is None else depth - len(pv)
                if depth is not None and required_depth <= 0:
                    break
                seen.add(self.pos.hash)
                m = self.tt.get_pv_move(
                    transposition_key(self.pos, len(pv)),
                    required_depth=required_depth,
                )
                if m is None or m not in self.pos.legal_moves():
                    break
                pv.append(m)
                undos.append((m, self.pos.make_move(m)))
        finally:
            while undos:
                move, undo = undos.pop()
                self.pos.unmake_move(move, undo)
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
        output_stream = self.output_stream if self.output_stream is not None else sys.stdout
        start, _limit = self._time_control_snapshot()
        el = max(int((time.monotonic() - start) * 1000), 1)
        nps = self.nodes * 1000 // el
        for i, (score, pv) in enumerate(pvs):
            pv_str = " ".join(move_to_uci(m) for m in pv) if pv else ""
            mpv = f" multipv {i + 1}" if self.multipv > 1 else ""
            if abs(score) > MATE_THRESHOLD:
                n = (MATE - abs(score) + 1) // 2
                print(f"info depth {d}{mpv} score mate {n if score > 0 else -n} nodes {self.nodes} nps {nps} time {el} pv {pv_str}", file=output_stream)
            else:
                print(f"info depth {d}{mpv} score cp {score} nodes {self.nodes} nps {nps} time {el} pv {pv_str}", file=output_stream)
        output_stream.flush()

    def search_with_pv(self, max_depth=MAX_PLY, silent=False):
        result = self._search_with_pv_impl(max_depth=max_depth, silent=silent)
        if not (self.is_ponder or self.is_infinite):
            self.mark_search_returned()
        return result

    def _search_with_pv_impl(self, max_depth=MAX_PLY, silent=False):
        max_depth = max(1, max_depth)
        legal_root = self.pos.legal_moves()
        if not legal_root:
            return None, []
        # UCI bestmove cannot express a draw claim. Automatic terminal results
        # must not be converted into an arbitrary fallback move at the root.
        if self.pos.automatic_draw_status() is not None:
            return None, []
        if self.searchmoves is not None:
            legal_root = [m for m in legal_root if m in self.searchmoves]
            if not legal_root:
                return None, []
        if self.root_excluded:
            legal_root = [m for m in legal_root if m not in self.root_excluded]
            if not legal_root:
                return None, []
        if self.node_limit is not None and self.node_limit <= 0:
            self.set_stop_reason("node_limit")
            m0 = legal_root[0] if legal_root else None
            return m0, ([m0] if m0 else [])
        if self.syzygy is not None and self.multipv == 1 and self.searchmoves is None:
            tb_move, tb_score = self.syzygy.probe_root(self.pos, stop_check=lambda: self._abort)
            if tb_move is not None:
                output_stream = self.output_stream if self.output_stream is not None else sys.stdout
                if not silent:
                    print("info string pychess-root-tablebase", file=output_stream)
                    if tb_score > MATE_THRESHOLD:
                        print(f"info depth 0 score mate {(MATE - tb_score + 1) // 2} pv {move_to_uci(tb_move)}", file=output_stream)
                    elif tb_score < -MATE_THRESHOLD:
                        print(f"info depth 0 score mate -{(MATE + tb_score + 1) // 2} pv {move_to_uci(tb_move)}", file=output_stream)
                    else:
                        print(f"info depth 0 score cp {tb_score} pv {move_to_uci(tb_move)}", file=output_stream)
                    output_stream.flush()
                return tb_move, [tb_move]

        if self.mate_limit is not None:
            max_depth = min(max_depth, 2 * self.mate_limit)

        effective_mpv = min(self.multipv, len(legal_root))
        best, best_pv, self.prev_score = None, [], 0
        last_partial_best = None
        for d in range(1, max_depth + 1):
            iter_start = time.monotonic()
            pvs = []
            iteration_complete = False

            if effective_mpv == 1:
                self.root_excluded = set()
                self.best = None
                score = self._aspiration(d) if (self.config.use_aspiration and d >= 4) else self.negamax(d, -INF, INF, 0)
                if self.best is not None and last_partial_best is None:
                    last_partial_best = self.best
                if self.stop:
                    break
                self.prev_score = score
                if self.best is not None:
                    best = self.best
                pv = self.extract_pv(first_move=best, depth=d) if self.config.use_tt else ([best] if best else [])
                best_pv = pv
                pvs = [(score, pv)]
                iteration_complete = bool(best is not None and pv)
            else:
                self.root_excluded = set()
                iteration_pvs = []
                first_move_seen = set()
                for pv_idx in range(effective_mpv):
                    if self.stop:
                        break
                    self.best = None
                    score = self._aspiration(d) if (self.config.use_aspiration and d >= 4 and pv_idx == 0) else self.negamax(d, -INF, INF, 0)
                    candidate = self.best
                    if self.stop or candidate is None:
                        break
                    pv = self.extract_pv(first_move=candidate, depth=d) if self.config.use_tt else [candidate]
                    if not pv or pv[0] in first_move_seen:
                        break
                    first_move_seen.add(pv[0])
                    iteration_pvs.append((score, pv))
                    if pv_idx == 0:
                        self.prev_score = score
                    self.root_excluded.add(candidate)

                self.root_excluded = set()
                if iteration_pvs and last_partial_best is None:
                    last_partial_best = iteration_pvs[0][1][0]
                if (
                    len(iteration_pvs) == effective_mpv
                    and len(first_move_seen) == effective_mpv
                    and not self.stop
                ):
                    # The whole MultiPV depth is now complete. Publish it as a
                    # unit, ordered by score, with distinct root moves.
                    pvs = sorted(iteration_pvs, key=lambda item: item[0], reverse=True)
                    best, best_pv = pvs[0][1][0], pvs[0][1]
                    iteration_complete = True
                else:
                    # Keep the prior complete depth. A partial line may be
                    # retained only as a legal fallback if no depth completed.
                    break

            if iteration_complete and pvs and not silent:
                self._print_info(d, pvs)
            if not iteration_complete:
                break
            if self.mate_limit is not None and pvs:
                top_score = pvs[0][0]
                if top_score > MATE_THRESHOLD and (MATE - top_score + 1) // 2 <= self.mate_limit:
                    break
            iter_time = time.monotonic() - iter_start
            start, limit = self._time_control_snapshot()
            if time.monotonic() - start + iter_time * 2 > limit:
                self.set_stop_reason("time_limit")
                break

        self.root_excluded = set()
        if best is None:
            best = last_partial_best if last_partial_best is not None else self.best
            if best is None:
                best = legal_root[0]
            best_pv = [best] if best is not None else []
        elif not best_pv:
            best_pv = [best]
        return best, best_pv
    def search(self, max_depth=MAX_PLY, silent=False):
        best, _ = self.search_with_pv(max_depth=max_depth, silent=silent)
        return best
