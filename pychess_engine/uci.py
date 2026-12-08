import sys
import threading
import time

from .book import OpeningBook
from .constants import MAX_PLY, START_FEN
from .eval import load_eval_file
from .position import Position, clone_position, move_to_uci, uci_to_move
from .search import Searcher, SearchConfig
from .syzygy import SyzygyManager
from .tt import TranspositionTable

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
        parsed = []
        for s in searchmoves_raw:
            m = uci_to_move(pos, s)
            if m is not None:
                parsed.append(m)
        searchmoves = parsed

    is_ponder = "ponder" in args
    is_infinite = "infinite" in args
    raw_depth = args.get("depth", MAX_PLY)
    depth = max(1, raw_depth) if "depth" in args else MAX_PLY
    raw_mate = args.get("mate")
    mate_limit = raw_mate if (raw_mate is not None and raw_mate > 0) else None

    result = {
        "depth": depth,
        "time": 2.0,
        "node_limit": args.get("nodes"),
        "mate_limit": mate_limit,
        "searchmoves": searchmoves,
        "is_ponder": is_ponder,
        "is_infinite": is_infinite,
        "real_budget": None,
    }

    def _compute_budget():
        tl = (args.get("wtime", 0) if pos.turn == "w" else args.get("btime", 0)) / 1000.0
        inc = (args.get("winc", 0) if pos.turn == "w" else args.get("binc", 0)) / 1000.0
        if tl <= 0:
            tl = 30.0
        tl = max(0.001, tl - move_overhead_ms / 1000.0)
        mtg = args.get("movestogo", 0)
        budget = (tl / 30.0 + inc * 0.5) if mtg <= 0 else (tl / mtg + inc * 0.5)
        return max(0.02, min(budget, tl * 0.5, 15.0))

    if is_ponder:
        result["time"] = 86400.0
        if "movetime" in args:
            result["real_budget"] = max(0.001, args["movetime"] / 1000.0)
        elif "wtime" in args or "btime" in args:
            result["real_budget"] = _compute_budget()
        else:
            result["real_budget"] = 5.0
    elif is_infinite:
        result["time"] = 86400.0
    elif "movetime" in args:
        result["time"] = max(0.001, args["movetime"] / 1000.0)
    elif "wtime" in args or "btime" in args:
        result["time"] = _compute_budget()
    elif "depth" in args:
        result["time"] = 30.0
    elif "nodes" in args or mate_limit is not None:
        result["time"] = 86400.0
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
        pos_copy,
        engine.tt,
        movetime=go_info["time"],
        node_limit=go_info["node_limit"],
        multipv=engine.multipv,
        syzygy=engine.syzygy,
        config=engine.config,
        searchmoves=go_info["searchmoves"],
        mate_limit=go_info["mate_limit"],
        is_ponder=is_ponder,
        is_infinite=is_infinite,
        real_budget=go_info["real_budget"] if is_ponder else None,
    )
    with engine.lock:
        engine.active_searcher = searcher

    def run():
        try:
            best, best_pv = searcher.search_with_pv(max_depth=go_info["depth"])
            if (is_ponder or is_infinite) and not searcher._abort and not searcher.ponder_hit_event.is_set():
                searcher.ponder_hit_event.wait()
            if searcher.superseded:
                return
            el = max(int((time.time() - searcher.start) * 1000), 1)
            print(f"info nodes {searcher.nodes} time {el}")
            pm = ""
            if best and len(best_pv) > 1:
                pm = f" ponder {move_to_uci(best_pv[1])}"
            print(f"bestmove {move_to_uci(best) if best else '0000'}{pm}")
            sys.stdout.flush()
        finally:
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
            mb = max(1, int(value))
            actual_mb, n = engine.tt.resize(mb)
            print(
                f"info string Hash={mb}MB requested -> {actual_mb:.1f}MB allocated "
                f"({n} entries, {100 * actual_mb / mb:.0f}%)",
                file=sys.stderr,
            )
        except ValueError:
            pass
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
            if line == "uci":
                print("id name PyChess v5.4.2")
                print("id author You")
                print("option name Hash type spin default 32 min 1 max 4096")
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
            elif line.startswith("setoption"):
                handle_setoption(engine, line.split())
            elif line == "register":
                print("registration ok")
            elif line == "d":
                print(f"FEN: {pos.to_fen()}")
                print(f"Hash: {pos.hash:016x}")
                for r in range(8):
                    print(" ".join(pos.board[r * 8:(r + 1) * 8]))
            elif line.startswith("position"):
                parts = line.split()
                if "fen" in parts:
                    idx = parts.index("fen")
                    fp = []
                    for t in parts[idx + 1:]:
                        if t == "moves":
                            break
                        fp.append(t)
                    pos.load_fen(" ".join(fp), strict=True)
                else:
                    pos.load_fen(START_FEN, strict=True)
                if "moves" in parts:
                    for mv in parts[parts.index("moves") + 1:]:
                        m = uci_to_move(pos, mv)
                        if m is None:
                            raise ValueError(f"Illegal move in position command: {mv}")
                        pos.make_move(m)
            elif line.startswith("go"):
                go_info = parse_go(pos, line.split(), move_overhead_ms=engine.move_overhead_ms)
                handle_go(engine, pos, go_info)
            elif line == "ponderhit":
                with engine.lock:
                    s = engine.active_searcher
                if s is not None and s.is_ponder:
                    if s.real_budget is not None:
                        s.start = time.time()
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
