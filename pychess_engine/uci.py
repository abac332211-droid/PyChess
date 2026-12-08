import sys
import threading
import time

from .book import OpeningBook
from .constants import MAX_PLY, START_FEN
from .eval import load_eval_file
from .position import Position, clone_position, move_to_uci, uci_to_move
from .search import Searcher, SearchConfig
from .syzygy import SyzygyManager
from .tt import MAX_HASH_MB, TranspositionTable

_GO_KEYWORDS = {
    "searchmoves", "ponder", "wtime", "btime", "winc", "binc",
    "movestogo", "depth", "nodes", "mate", "movetime", "infinite",
}


class EngineState:
    def __init__(self):
        self.hash_mb = 32
        self.multipv = 1
        self.deterministic = False
        self.own_book = True
        self.move_overhead_ms = 30
        self.threads = 1
        self.chess960 = False
        self.ponder = False
        self.tt = TranspositionTable(self.hash_mb)
        self.syzygy = SyzygyManager(max_pieces=5)
        self.book = OpeningBook()
        self.config = SearchConfig()
        self.active_searcher = None
        self.lock = threading.Lock()


def parse_go(pos, parts, move_overhead_ms=30):
    args = {}
    searchmoves_raw = []
    has_searchmoves = False
    i = 1
    while i < len(parts):
        t = parts[i]
        if t in ("depth", "movetime", "wtime", "btime", "winc", "binc", "movestogo", "nodes", "mate"):
            try:
                args[t] = int(parts[i + 1])
            except (IndexError, ValueError):
                pass
            i += 2
        elif t == "searchmoves":
            has_searchmoves = True
            i += 1
            while i < len(parts) and parts[i] not in _GO_KEYWORDS:
                searchmoves_raw.append(parts[i])
                i += 1
        elif t in ("infinite", "ponder"):
            args[t] = True
            i += 1
        else:
            i += 1

    searchmoves = None
    if has_searchmoves:
        searchmoves = [m for s in searchmoves_raw if (m := uci_to_move(pos, s)) is not None]

    is_ponder = "ponder" in args
    is_infinite = "infinite" in args
    depth = max(1, args["depth"]) if "depth" in args else MAX_PLY
    raw_mate = args.get("mate")
    mate_limit = raw_mate if (raw_mate is not None and raw_mate > 0) else None
    overhead = max(0, int(move_overhead_ms))

    result = {
        "depth": depth, "time": 2.0, "node_limit": args.get("nodes"),
        "mate_limit": mate_limit, "searchmoves": searchmoves,
        "is_ponder": is_ponder, "is_infinite": is_infinite, "real_budget": None,
    }

    def _compute_budget():
        time_key = "wtime" if pos.turn == "w" else "btime"
        inc_key = "winc" if pos.turn == "w" else "binc"
        inc_sec = max(0, args.get(inc_key, 0)) / 1000.0
        if time_key not in args:
            avail = max(0.001, 30.0 - overhead / 1000.0)
        else:
            avail = max(1, max(0, args[time_key]) - overhead) / 1000.0
        mtg = args.get("movestogo", 0)
        budget = (avail / 30.0 + inc_sec * 0.5) if mtg <= 0 else (avail / mtg + inc_sec * 0.5)
        if avail > 0.02:
            return max(0.02, min(budget, avail * 0.5, 15.0))
        return max(0.001, min(budget, avail))

    if is_ponder:
        result["time"] = float("inf")
        if "movetime" in args:
            result["real_budget"] = max(0.001, (args["movetime"] - overhead) / 1000.0)
        elif "wtime" in args or "btime" in args:
            result["real_budget"] = _compute_budget()
        else:
            result["real_budget"] = 5.0
    elif is_infinite:
        result["time"] = float("inf")
    elif "movetime" in args:
        result["time"] = max(0.001, (args["movetime"] - overhead) / 1000.0)
    elif "wtime" in args or "btime" in args:
        result["time"] = _compute_budget()
    elif "depth" in args or "nodes" in args or mate_limit is not None:
        result["time"] = float("inf")
    return result


def stop_active_search(engine, superseded=False):
    with engine.lock:
        old = engine.active_searcher
    if old is None:
        return
    old.request_stop(superseded=superseded)
    thread = old.thread
    if thread is not None and thread is not threading.current_thread():
        thread.join()
    old.done_event.wait()
    with engine.lock:
        if engine.active_searcher is old:
            engine.active_searcher = None


def handle_go(engine, pos, go_info):
    stop_active_search(engine, superseded=True)
    pos_copy = clone_position(pos)
    is_ponder = go_info["is_ponder"]
    is_infinite = go_info.get("is_infinite", False)

    if not is_ponder and not is_infinite and engine.own_book and go_info["searchmoves"] is None:
        bm = engine.book.probe(pos_copy, deterministic=engine.deterministic)
        if bm is not None:
            print("info string book move")
            print(f"bestmove {move_to_uci(bm)}")
            sys.stdout.flush()
            return None

    searcher = Searcher(
        pos_copy, engine.tt, movetime=go_info["time"], node_limit=go_info["node_limit"],
        multipv=engine.multipv, syzygy=engine.syzygy, config=engine.config,
        searchmoves=go_info["searchmoves"], mate_limit=go_info["mate_limit"],
        is_ponder=is_ponder, is_infinite=is_infinite,
        real_budget=go_info["real_budget"] if is_ponder else None,
    )
    with engine.lock:
        engine.active_searcher = searcher

    def run():
        try:
            best, best_pv = searcher.search_with_pv(max_depth=go_info["depth"])
            searcher.search_completed_event.set()
            if (is_ponder or is_infinite) and not searcher._abort and not searcher.ponder_hit_event.is_set():
                searcher.ponder_hit_event.wait()
            if searcher.superseded:
                return
            el = max(int((time.monotonic() - searcher.start) * 1000), 1)
            print(f"info nodes {searcher.nodes} time {el}")
            pm = f" ponder {move_to_uci(best_pv[1])}" if (engine.ponder and best and len(best_pv) > 1) else ""
            print(f"bestmove {move_to_uci(best) if best else '0000'}{pm}")
            sys.stdout.flush()
        finally:
            searcher.search_completed_event.set()
            with engine.lock:
                if engine.active_searcher is searcher:
                    engine.active_searcher = None
            searcher.done_event.set()

    t = threading.Thread(target=run, daemon=True)
    searcher.thread = t
    t.start()
    return searcher


def handle_setoption(engine, tokens):
    if len(tokens) < 4 or tokens[0].lower() != "setoption" or tokens[1].lower() != "name":
        return
    try:
        value_idx = next(i for i in range(2, len(tokens)) if tokens[i].lower() == "value")
    except StopIteration:
        return
    name = " ".join(tokens[2:value_idx]).lower().strip()
    value = " ".join(tokens[value_idx + 1:]).strip()
    if not name or not value:
        return

    if name in ("hash", "syzygypath", "evalfile"):
        stop_active_search(engine, superseded=True)

    if name == "hash":
        try:
            req_mb = int(value)
        except ValueError:
            return
        if req_mb < 1 or req_mb > MAX_HASH_MB:
            print(f"info string Hash={req_mb} out of bounds [1, {MAX_HASH_MB}]; clamping", file=sys.stderr)
        mb = max(1, min(req_mb, MAX_HASH_MB))
        try:
            actual_mb, n = engine.tt.resize(mb)
            engine.hash_mb = mb
            print(f"info string Hash={mb}MB requested -> {actual_mb:.1f}MB allocated ({n} entries, {100 * actual_mb / mb:.0f}%)", file=sys.stderr)
        except MemoryError as e:
            print(f"info string {e}", file=sys.stderr)
    elif name == "multipv":
        try:
            engine.multipv = max(1, min(int(value), 64))
        except ValueError:
            pass
    elif name == "deterministic":
        engine.deterministic = value.lower() in ("true", "1")
    elif name == "ownbook":
        engine.own_book = value.lower() in ("true", "1")
    elif name == "syzygypath":
        engine.syzygy.set_path(value if value != "<empty>" else None)
    elif name == "uci_chess960":
        if value.lower() in ("true", "1"):
            print("info string Chess960 not supported; ignoring", file=sys.stderr)
        engine.chess960 = False
    elif name == "threads":
        try:
            req = max(1, int(value))
        except ValueError:
            req = 1
        if req > 1:
            print("info string Threads > 1 not supported in Python; clamped to 1", file=sys.stderr)
        engine.threads = 1
    elif name == "ponder":
        engine.ponder = value.lower() in ("true", "1")
    elif name == "move overhead":
        try:
            engine.move_overhead_ms = max(0, int(value))
        except ValueError:
            pass
    elif name == "evalfile":
        if value and value != "<empty>":
            load_eval_file(value)


def uci_loop(engine=None, input_stream=None):
    if engine is None:
        engine = EngineState()
    if input_stream is None:
        input_stream = sys.stdin

    pos = Position()
    for raw in input_stream:
        line = raw.strip()
        if not line:
            continue
        try:
            parts = line.split()
            cmd = parts[0]
            if line == "uci":
                print("id name PyChess v5.4.5")
                print("id author You")
                print(f"option name Hash type spin default 32 min 1 max {MAX_HASH_MB}")
                print("option name Threads type spin default 1 min 1 max 1")
                print("option name MultiPV type spin default 1 min 1 max 64")
                print("option name Ponder type check default false")
                print("option name OwnBook type check default true")
                print("option name Deterministic type check default false")
                print("option name Move Overhead type spin default 30 min 0 max 5000")
                print("option name SyzygyPath type string default <empty>")
                print("option name EvalFile type string default <empty>")
                print("uciok")
            elif line == "isready":
                print("readyok")
            elif line == "ucinewgame":
                stop_active_search(engine, superseded=True)
                engine.tt.clear()
                pos = Position()
            elif cmd == "setoption":
                handle_setoption(engine, parts)
            elif line == "register":
                print("registration ok")
            elif line == "d":
                print(f"FEN: {pos.to_fen()}\nHash: {pos.hash:016x}")
                for r in range(8):
                    print(" ".join(pos.board[r * 8:(r + 1) * 8]))
            elif cmd == "position":
                tmp_pos = Position(START_FEN, strict_fen=True)
                if "fen" in parts:
                    idx = parts.index("fen")
                    fp = []
                    for t in parts[idx + 1:]:
                        if t == "moves":
                            break
                        fp.append(t)
                    tmp_pos.load_fen(" ".join(fp), strict=True)
                if "moves" in parts:
                    for mv in parts[parts.index("moves") + 1:]:
                        m = uci_to_move(tmp_pos, mv)
                        if m is None:
                            raise ValueError(f"Illegal move in position command: {mv}")
                        tmp_pos.make_move(m)
                pos = tmp_pos
            elif cmd == "go":
                handle_go(engine, pos, parse_go(pos, parts, move_overhead_ms=engine.move_overhead_ms))
            elif line == "ponderhit":
                with engine.lock:
                    s = engine.active_searcher
                if s is not None and s.is_ponder:
                    if s.real_budget is not None:
                        s.start = time.monotonic()
                        s.limit = s.real_budget
                        s.real_budget = None
                    s.ponder_hit_event.set()
            elif line == "stop":
                stop_active_search(engine, superseded=False)
            elif line == "quit":
                stop_active_search(engine, superseded=True)
                break
        except Exception as e:
            print(f"info string error: {e}", file=sys.stderr)
        sys.stdout.flush()

3. ملف التشغيل الرئيسي engine.py

#!/usr/bin/env python3
import os
import sys
import time
import unittest

from pychess_engine.constants import START_FEN, compute_zobrist
from pychess_engine.eval import VERIFY_FENS, load_eval_file, verify_tapered_eval
from pychess_engine.perft import PERFT_SUITE, perft, perft_divide
from pychess_engine.position import Position
from pychess_engine.uci import EngineState, uci_loop

sys.setrecursionlimit(10000)


def run_perft():
    all_ok = True
    for name, fen, expected in PERFT_SUITE:
        print(f"\n=== {name} ===")
        for d, exp in enumerate(expected, 1):
            pos = Position(fen)
            t0 = time.monotonic()
            n = perft(pos, d)
            ok = "OK" if n == exp else f"FAIL (expected {exp})"
            if n != exp:
                all_ok = False
            print(f"  perft({d}) = {n:>9}  {ok}  ({time.monotonic() - t0:.2f}s)")
    return all_ok


def run_verify(allow_partial=False):
    print("=" * 60 + "\nVerify: Tapered Eval (18 FENs) + Forward/Backward Zobrist\n" + "=" * 60)
    executed = passed = failed = skipped = 0
    for i, fen in enumerate(VERIFY_FENS, 1):
        ok, data = verify_tapered_eval(Position, fen)
        if ok is None:
            print(f"  {i:2d}. SKIP: {data}")
            skipped += 1
            continue
        executed += 1
        e_eng, e_tun, diff = data
        if ok:
            passed += 1
            print(f"  {i:2d}. OK   engine={e_eng:6.1f} tuner={e_tun:8.3f} diff={diff:.4f}")
        else:
            failed += 1
            print(f"  {i:2d}. FAIL engine={e_eng:6.1f} tuner={e_tun:8.3f} diff={diff:.4f}")

    zob_fens = [
        START_FEN, "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1",
        "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
        "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
        "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1",
        "rnbqkbnr/ppp1p1pp/8/3pPp2/8/8/PPPP1PPP/RNBQKBNR w KQkq f6 0 3",
    ]
    zob_ok, zob_checks = True, 0
    for fen in zob_fens:
        pos = Position(fen)
        h0, fen0, hist0 = pos.hash, pos.to_fen(), pos.history[:]
        for m in pos.legal_moves():
            zob_checks += 1
            undo = pos.make_move(m)
            if pos.hash != compute_zobrist(pos.board, pos.turn, pos.castling, pos.ep) or pos.history[-1] != pos.hash:
                zob_ok = False
                break
            pos.unmake_move(m, undo)
            if pos.hash != h0 or pos.to_fen() != fen0 or pos.history != hist0:
                zob_ok = False
                break
        if not zob_ok:
            print(f"  Zobrist FAIL on {fen}")
            break

    print(f"Eval summary: executed={executed}, passed={passed}, failed={failed}, skipped={skipped}")
    print(f"Zobrist summary: checks={zob_checks}, status={'PASS' if zob_ok else 'FAIL'}")
    if failed > 0 or not zob_ok:
        print("Verify STATUS: FAIL")
        return False
    if skipped > 0 and not allow_partial:
        print("Verify STATUS: INCOMPLETE (missing dependency; re-run with --partial)")
        return False
    print("Verify STATUS: " + ("PARTIAL" if skipped > 0 else "PASS (18/18 eval + Zobrist)"))
    return True


def run_selftest():
    tests_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests")
    res = unittest.TextTestRunner(verbosity=2).run(unittest.TestLoader().discover(tests_dir))
    skipped = len(res.skipped)
    executed = res.testsRun - skipped
    print(f"Selftest summary: ran={res.testsRun}, executed={executed}, skipped={skipped}, failures={len(res.failures)}, errors={len(res.errors)}")
    return res.wasSuccessful() and executed > 0


if __name__ == "__main__":
    args, evalfile, remaining, i = sys.argv[1:], None, [], 0
    while i < len(args):
        a = args[i]
        if a == "--evalfile":
            if i + 1 >= len(args):
                sys.exit(2)
            evalfile, i = args[i + 1], i + 2
        elif a.startswith("--evalfile="):
            evalfile, i = a.split("=", 1)[1], i + 1
        else:
            remaining.append(a)
            i += 1
    if evalfile and not load_eval_file(evalfile):
        sys.exit(2)
    if remaining:
        cmd = remaining[0]
        if cmd == "perft":
            sys.exit(0 if run_perft() else 1)
        if cmd == "divide":
            depth = int(remaining[1]) if len(remaining) > 1 else 2
            fen = " ".join(remaining[2:]) if len(remaining) > 2 else START_FEN
            res, total = perft_divide(Position(fen), depth)
            for k, v in res.items():
                print(f"{k}: {v}")
            print(f"\nNodes searched: {total}")
            sys.exit(0)
        if cmd == "verify":
            sys.exit(0 if run_verify(allow_partial="--partial" in remaining[1:]) else 1)
        if cmd == "selftest":
            sys.exit(0 if run_selftest() else 1)
        sys.exit(2)
    uci_loop(EngineState())

4. جميع ملفات tests/ (9 ملفات كاملة)
