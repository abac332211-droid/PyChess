import re
import sys
import threading
import time

from .book import OpeningBook
from .constants import MAX_PLY, START_FEN
from .eval import load_eval_file, reset_eval_defaults
from .position import Position, clone_position, move_to_uci, uci_to_move
from .search import Searcher, SearchConfig
from .syzygy import SyzygyManager
from .tt import MAX_HASH_MB, TranspositionTable

_GO_KEYWORDS = {
    "searchmoves", "ponder", "wtime", "btime", "winc", "binc",
    "movestogo", "depth", "nodes", "mate", "movetime", "infinite",
}

_MAX_UCI_TIME_MS = 86_400_000  # 24 hours
_MAX_UCI_NODES = (1 << 63) - 1
_MAX_MOVE_OVERHEAD_MS = 5_000
# Must be shorter than EngineBridge.STOP_TIMEOUT so the parent can reap a
# worker process whose Python thread is blocked in a non-cooperative call.
UCI_STOP_TIMEOUT_SECONDS = 1.5


class SearchStopTimeout(TimeoutError):
    """Raised when a search worker ignores its bounded cooperative stop."""


class _ScoreTrackingStream:
    """Forward UCI output while recording whether this search published a score."""

    def __init__(self, stream):
        self.stream = stream
        self.has_score = False
        self._pending = ""

    def write(self, text):
        written = self.stream.write(text)
        self._pending += text
        while "\n" in self._pending:
            line, self._pending = self._pending.split("\n", 1)
            if (
                line.startswith("info ")
                and not line.startswith("info string ")
                and (" score cp " in line or " score mate " in line)
            ):
                self.has_score = True
        return written

    def flush(self):
        return self.stream.flush()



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
    numeric_keys = {
        "depth", "movetime", "wtime", "btime", "winc", "binc",
        "movestogo", "nodes", "mate",
    }
    while i < len(parts):
        token = parts[i]
        if token in numeric_keys:
            if token in args:
                raise ValueError(f"Duplicate go parameter: {token}")
            if i + 1 >= len(parts) or parts[i + 1] in _GO_KEYWORDS:
                raise ValueError(f"Missing numeric value for go parameter: {token}")
            raw_value = parts[i + 1]
            if re.fullmatch(r"[0-9]+", raw_value) is None:
                raise ValueError(f"Invalid numeric value for go parameter: {token}")
            value = int(raw_value)
            if (token in ("depth", "nodes", "mate") and value < 1) or value < 0:
                raise ValueError(f"Out-of-range value for go parameter: {token}")

            limits = {
                "depth": MAX_PLY,
                "mate": MAX_PLY,
                "nodes": _MAX_UCI_NODES,
                "movestogo": MAX_PLY,
                "movetime": _MAX_UCI_TIME_MS,
                "wtime": _MAX_UCI_TIME_MS,
                "btime": _MAX_UCI_TIME_MS,
                "winc": _MAX_UCI_TIME_MS,
                "binc": _MAX_UCI_TIME_MS,
            }
            if value > limits[token]:
                raise ValueError(
                    f"Out-of-range value for go parameter: {token} (max {limits[token]})"
                )
            args[token] = value
            i += 2
        elif token == "searchmoves":
            if has_searchmoves:
                raise ValueError("Duplicate searchmoves parameter")
            has_searchmoves = True
            i += 1
            while i < len(parts) and parts[i] not in _GO_KEYWORDS:
                searchmoves_raw.append(parts[i])
                i += 1
            if not searchmoves_raw:
                raise ValueError("searchmoves requires at least one legal UCI move")
        elif token in ("infinite", "ponder"):
            if token in args:
                raise ValueError(f"Duplicate go parameter: {token}")
            args[token] = True
            i += 1
        else:
            raise ValueError(f"Unknown or malformed go parameter: {token}")

    searchmoves = None
    if has_searchmoves:
        searchmoves = []
        seen_moves = set()
        for raw_move in searchmoves_raw:
            move = uci_to_move(pos, raw_move)
            if move is None:
                raise ValueError(f"Invalid or illegal searchmoves move: {raw_move}")
            if move in seen_moves:
                raise ValueError(f"Duplicate searchmoves move: {raw_move}")
            seen_moves.add(move)
            searchmoves.append(move)

    is_ponder = "ponder" in args
    is_infinite = "infinite" in args
    depth = args["depth"] if "depth" in args else MAX_PLY
    raw_mate = args.get("mate")
    mate_limit = raw_mate if raw_mate is not None else None
    overhead = int(move_overhead_ms)
    if not 0 <= overhead <= _MAX_MOVE_OVERHEAD_MS:
        raise ValueError(
            f"Move Overhead must be between 0 and {_MAX_MOVE_OVERHEAD_MS} milliseconds"
        )

    result = {
        "depth": depth, "time": 2.0, "node_limit": args.get("nodes"),
        "mate_limit": mate_limit, "searchmoves": searchmoves,
        "is_ponder": is_ponder, "is_infinite": is_infinite, "real_budget": None,
    }

    def _compute_budget():
        time_key = "wtime" if pos.turn == "w" else "btime"
        inc_key = "winc" if pos.turn == "w" else "binc"
        inc_sec = args.get(inc_key, 0) / 1000.0
        if time_key not in args:
            avail = max(0.001, 30.0 - overhead / 1000.0)
        else:
            avail = max(1, args[time_key] - overhead) / 1000.0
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

def parse_position_command(parts):
    """Parse a complete UCI position command without mutating live engine state."""
    if not isinstance(parts, (list, tuple)) or len(parts) < 2 or parts[0] != "position":
        raise ValueError("Expected: position startpos [moves ...] or position fen <six FEN fields> [moves ...]")

    if parts[1] == "startpos":
        position = Position(START_FEN, strict_fen=True)
        next_index = 2
    elif parts[1] == "fen":
        fen_fields = parts[2:8]
        if len(fen_fields) != 6:
            raise ValueError("position fen requires exactly six FEN fields")
        position = Position(" ".join(fen_fields), strict_fen=True)
        next_index = 8
    else:
        raise ValueError("position must start with 'startpos' or 'fen'")

    if next_index == len(parts):
        return position
    if parts[next_index] != "moves":
        raise ValueError("Unexpected token after position; expected 'moves'")
    next_index += 1
    if next_index == len(parts):
        raise ValueError("'moves' must be followed by at least one legal UCI move")

    for move_text in parts[next_index:]:
        if position.automatic_draw_status() is not None:
            raise ValueError("Moves cannot continue after an automatic game-ending result")
        move = uci_to_move(position, move_text)
        if move is None:
            raise ValueError(f"Illegal move in position command: {move_text}")
        position.make_move(move)
    return position


def stop_active_search(engine, superseded=False, reason='external_stop'):
    """Request cancellation and wait only for a bounded interval.

    A Python thread cannot be safely force-killed. If it does not stop in time,
    keep it registered as active, suppress any late bestmove, and fail closed;
    callers must not start a replacement search or mutate shared resources.
    The parent EngineBridge owns process-level termination and reaping.
    """
    with engine.lock:
        old = engine.active_searcher
    if old is None:
        return

    old.request_stop(superseded=superseded, reason=reason)
    thread = old.thread
    if thread is threading.current_thread():
        old.request_stop(superseded=True, reason=reason)
        raise SearchStopTimeout("search worker cannot synchronously join itself")

    deadline = time.monotonic() + UCI_STOP_TIMEOUT_SECONDS
    if thread is not None:
        thread.join(timeout=max(0.0, deadline - time.monotonic()))
        if thread.is_alive():
            old.request_stop(superseded=True, reason=reason)
            raise SearchStopTimeout(
                f"search worker did not stop within {UCI_STOP_TIMEOUT_SECONDS:.1f}s"
            )

    remaining = max(0.0, deadline - time.monotonic())
    if not old.done_event.wait(timeout=remaining):
        old.request_stop(superseded=True)
        raise SearchStopTimeout(
            f"search worker did not signal completion within {UCI_STOP_TIMEOUT_SECONDS:.1f}s"
        )

    with engine.lock:
        if engine.active_searcher is old:
            engine.active_searcher = None


def handle_go(engine, pos, go_info, output_stream=None, error_stream=None):
    output_stream = output_stream if output_stream is not None else sys.stdout
    error_stream = error_stream if error_stream is not None else sys.stderr
    stop_active_search(engine, superseded=True)
    pos_copy = clone_position(pos)
    is_ponder = go_info["is_ponder"]
    is_infinite = go_info.get("is_infinite", False)

    if (
        pos_copy.automatic_draw_status() is None
        and not is_ponder
        and not is_infinite
        and engine.own_book
        and go_info["searchmoves"] is None
    ):
        bm = engine.book.probe(pos_copy, deterministic=engine.deterministic)
        if bm is not None:
            print("info string book move", file=output_stream)
            print(f"bestmove {move_to_uci(bm)}", file=output_stream)
            output_stream.flush()
            return None

    score_stream = _ScoreTrackingStream(output_stream)
    searcher = Searcher(
        pos_copy, engine.tt, movetime=go_info["time"], node_limit=go_info["node_limit"],
        multipv=engine.multipv, syzygy=engine.syzygy, config=engine.config,
        searchmoves=go_info["searchmoves"], mate_limit=go_info["mate_limit"],
        is_ponder=is_ponder, is_infinite=is_infinite,
        real_budget=go_info["real_budget"] if is_ponder else None,
        output_stream=score_stream,
    )
    with engine.lock:
        engine.active_searcher = searcher

    def run():
        try:
            best, best_pv = searcher.search_with_pv(max_depth=go_info["depth"])
            # Fastchess -strict requires a score-bearing info line for each move.
            # If this search could not complete even its first scored depth, publish
            # a fresh static root evaluation (depth 0), never a stale prior score.
            if (
                not searcher.superseded
                and not score_stream.has_score
                and best is not None
                and best in pos_copy.legal_moves()
                and pos_copy.automatic_draw_status() is None
            ):
                try:
                    static_score = pos_copy.evaluate()
                except Exception as score_exc:
                    print(
                        f"static fallback evaluation unavailable: {type(score_exc).__name__}: {score_exc}",
                        file=error_stream,
                    )
                else:
                    print(f"info depth 0 score cp {static_score}", file=score_stream)
                    score_stream.flush()
            searcher.search_completed_event.set()
            if (is_ponder or is_infinite) and not searcher._abort and not searcher.ponder_hit_event.is_set():
                searcher.ponder_hit_event.wait()
            reason = searcher.finalize_stop_reason("unknown" if searcher._abort else "natural_completion")
            print(f"info string pychess_search_stop_reason={reason}", file=output_stream)
            output_stream.flush()
            if searcher.superseded:
                return
            start, _limit = searcher._time_control_snapshot()
            el = max(int((time.monotonic() - start) * 1000), 1)
            print(f"info nodes {searcher.nodes} time {el}", file=output_stream)
            pm = f" ponder {move_to_uci(best_pv[1])}" if (engine.ponder and best and len(best_pv) > 1) else ""
            print(f"bestmove {move_to_uci(best) if best else '0000'}{pm}", file=output_stream)
            output_stream.flush()
        except Exception as exc:
            searcher.finalize_stop_reason("unknown")
            print(f"info string search failed: {type(exc).__name__}: {exc}", file=error_stream)
            searcher.search_completed_event.set()
            if not searcher.superseded:
                print(f"info string pychess_search_stop_reason={searcher.stop_reason}", file=output_stream)
                print("info string no evaluation is available", file=output_stream)
                print("bestmove 0000", file=output_stream)
                output_stream.flush()
        finally:
            searcher.search_completed_event.set()
            # Keep the worker registered until stop_active_search joins it.
            # A completion event can be observed just before this thread exits.
            searcher.done_event.set()

    t = threading.Thread(target=run, daemon=True)
    searcher.thread = t
    t.start()
    return searcher


def handle_setoption(engine, tokens, error_stream=None):
    error_stream = error_stream if error_stream is not None else sys.stderr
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
            print(f"info string Hash={req_mb} out of bounds [1, {MAX_HASH_MB}]; clamping", file=error_stream)
        mb = max(1, min(req_mb, MAX_HASH_MB))
        try:
            actual_mb, n = engine.tt.resize(mb)
            engine.hash_mb = mb
            print(f"info string Hash={mb}MB requested -> {actual_mb:.1f}MB allocated ({n} entries, {100 * actual_mb / mb:.0f}%)", file=error_stream)
        except MemoryError as e:
            print(f"info string {e}", file=error_stream)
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
        old_reader, old_path = engine.syzygy.reader, engine.syzygy.path
        engine.syzygy.set_path(value if value != "<empty>" else None)
        if engine.syzygy.reader is not old_reader or engine.syzygy.path != old_path:
            # Tablebase-derived scores may be stored by ancestors in the TT.
            # Clear even if closing the detached old reader reports an error.
            engine.tt.clear()
    elif name == "uci_chess960":
        if value.lower() in ("true", "1"):
            print("info string Chess960 not supported; ignoring", file=error_stream)
        engine.chess960 = False
    elif name == "threads":
        try:
            req = max(1, int(value))
        except ValueError:
            req = 1
        if req > 1:
            print("info string Threads > 1 not supported in Python; clamped to 1", file=error_stream)
        engine.threads = 1
    elif name == "ponder":
        engine.ponder = value.lower() in ("true", "1")
    elif name == "move overhead":
        try:
            requested = int(value)
            if requested < 0 or requested > _MAX_MOVE_OVERHEAD_MS:
                print(
                    f"info string Move Overhead={requested} out of bounds "
                    f"[0, {_MAX_MOVE_OVERHEAD_MS}]; clamping",
                    file=error_stream,
                )
            engine.move_overhead_ms = max(0, min(requested, _MAX_MOVE_OVERHEAD_MS))
        except ValueError:
            pass
    elif name == "evalfile":
        if value.lower() == "<empty>":
            reset_eval_defaults()
            engine.tt.clear()
            print("info string EvalFile cleared; default evaluation restored", file=error_stream)
        elif load_eval_file(value):
            # Cached scores depend on the active evaluation parameters.
            engine.tt.clear()


def uci_loop(engine=None, input_stream=None, output_stream=None, error_stream=None):
    if engine is None:
        engine = EngineState()
    if input_stream is None:
        input_stream = sys.stdin
    if output_stream is None:
        output_stream = sys.stdout
    if error_stream is None:
        error_stream = sys.stderr

    pos = Position()
    stop_timed_out = False
    for raw in input_stream:
        line = raw.strip()
        if not line:
            continue
        try:
            parts = line.split()
            cmd = parts[0]
            if line == "uci":
                print("id name PyChess v5.4.5", file=output_stream)
                print("id author You", file=output_stream)
                print(f"option name Hash type spin default 32 min 1 max {MAX_HASH_MB}", file=output_stream)
                print("option name Threads type spin default 1 min 1 max 1", file=output_stream)
                print("option name MultiPV type spin default 1 min 1 max 64", file=output_stream)
                print("option name Ponder type check default false", file=output_stream)
                print("option name OwnBook type check default true", file=output_stream)
                print("option name Deterministic type check default false", file=output_stream)
                print("option name Move Overhead type spin default 30 min 0 max 5000", file=output_stream)
                print("option name SyzygyPath type string default <empty>", file=output_stream)
                print("option name EvalFile type string default <empty>", file=output_stream)
                print("uciok", file=output_stream)
            elif line == "isready":
                print("readyok", file=output_stream)
            elif line == "ucinewgame":
                stop_active_search(engine, superseded=True)
                engine.tt.clear()
                pos = Position()
            elif cmd == "setoption":
                handle_setoption(engine, parts, error_stream)
            elif line == "register":
                print("registration ok", file=output_stream)
            elif line == "d":
                print(f"FEN: {pos.to_fen()}\nHash: {pos.hash:016x}", file=output_stream)
                for r in range(8):
                    print(" ".join(pos.board[r * 8:(r + 1) * 8]), file=output_stream)
            elif cmd == "position":
                pos = parse_position_command(parts)
            elif cmd == "go":
                handle_go(engine, pos, parse_go(pos, parts, move_overhead_ms=engine.move_overhead_ms), output_stream, error_stream)
            elif line == "ponderhit":
                with engine.lock:
                    s = engine.active_searcher
                if s is not None and s.is_ponder:
                    s.on_ponderhit()
            elif line == "stop":
                stop_active_search(engine, superseded=False)
            elif line == "quit":
                stop_active_search(engine, superseded=True, reason="process_shutdown")
                break
        except SearchStopTimeout as e:
            # The engine process is no longer safe to reuse. The parent bridge
            # will reap this process; do not accept another command while the
            # old worker may still be executing.
            stop_timed_out = True
            message = f"fatal UCI search stop timeout: {e}"
            print(f"info string {message}", file=output_stream)
            print(message, file=error_stream)
            output_stream.flush()
            break
        except Exception as e:
            print(f"info string error: {e}", file=error_stream)
        output_stream.flush()
    # EOF is a shutdown event too. If cancellation already timed out, the
    # worker was marked superseded and the parent process must reap this UCI
    # process instead of waiting on an unkillable Python thread.
    if not stop_timed_out:
        try:
            stop_active_search(engine, superseded=True, reason="process_shutdown")
        except SearchStopTimeout as e:
            print(f"fatal UCI shutdown timeout: {e}", file=error_stream)
