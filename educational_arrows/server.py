#!/usr/bin/env python3
"""Local PyChess Educational Arrows MVP (standard-library HTTP server)."""
from __future__ import annotations

import json
import queue
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, urlsplit

ROOT = Path(__file__).resolve().parents[1]
WEB_ROOT = ROOT / "web"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pychess_engine.position import Position, move_to_uci, uci_to_move

START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
SQUARE_RE = re.compile(r"^[a-h][1-8]$")
MAX_REQUEST_BYTES = 32768
DEFAULT_DEPTH = 3
MAX_DEPTH = 8

PIECE_AR = {
    "P": "بيدق", "N": "حصان", "B": "فيل", "R": "قلعة", "Q": "وزير", "K": "ملك",
    "p": "بيدق", "n": "حصان", "b": "فيل", "r": "قلعة", "q": "وزير", "k": "ملك",
}


def build_uci_position_command(
    start_fen: str,
    moves: list[str],
    expected_fen: str | None = None,
) -> str:
    """Build a validated UCI position command with its complete move history."""
    if not isinstance(start_fen, str):
        raise ValueError("startFen must be a FEN string")
    if not isinstance(moves, list) or len(moves) > 2048:
        raise ValueError("moves must be a complete UCI history of at most 2048 moves")

    pos = Position(start_fen, strict_fen=True)
    fen_fields = pos.to_fen().split()
    normalized = []
    for index, raw_move in enumerate(moves):
        if not isinstance(raw_move, str) or not re.fullmatch(r"[a-h][1-8][a-h][1-8][qrbn]?", raw_move):
            raise ValueError(f"Invalid UCI move at history index {index}")
        if automatic_game_status(pos) is not None:
            raise ValueError("Game history contains moves after the game already ended")
        move = uci_to_move(pos, raw_move)
        if move is None:
            raise ValueError(f"Illegal UCI move at history index {index}: {raw_move}")
        normalized.append(move_to_uci(move))
        pos.make_move(move)

    if expected_fen is not None and pos.to_fen() != expected_fen:
        raise ValueError("FEN does not match the supplied complete move history")

    command = "position fen " + " ".join(fen_fields)
    if normalized:
        command += " moves " + " ".join(normalized)
    return command


def square_index(square: str) -> int:
    if not isinstance(square, str) or not SQUARE_RE.fullmatch(square):
        raise ValueError("Invalid square")
    return (8 - int(square[1])) * 8 + (ord(square[0]) - ord("a"))


def legal_moves_for_square(fen: str, square: str) -> tuple[Position, list[tuple]]:
    pos = Position(fen, strict_fen=True)
    origin = square_index(square)
    piece = pos.board[origin]
    if piece == ".":
        raise ValueError("No piece on selected square")
    if piece.isupper() != (pos.turn == "w"):
        raise ValueError("Select a piece belonging to the side to move")
    moves = [move for move in pos.legal_moves() if move[0] == origin]
    return pos, moves


def score_order_key(score: dict) -> tuple[int, int]:
    """Order outcomes without treating mate distances as centipawns."""
    kind = score.get("kind")
    value = int(score.get("value", 0))
    if kind == "mate":
        if value > 0:
            return (2, -value)
        return (0, abs(value))
    if kind == "cp":
        return (1, value)
    raise ValueError(f"Unsupported UCI score kind: {kind!r}")


def score_text(score: dict) -> str:
    if score.get("kind") == "mate":
        value = int(score.get("value", 0))
        if value > 0:
            return f"مات لصالحك خلال {value} نقلة"
        if value == 0:
            return "مات ضدك الآن"
        return f"مات ضدك خلال {abs(value)} نقلة"
    cp = int(score.get("value", 0))
    return f"{cp / 100:+.2f}"


def classify_candidates(candidates: list[dict]) -> list[dict]:
    """Classify relative strength using CP gaps or mate-distance gaps only."""
    ordered = sorted(candidates, key=lambda item: score_order_key(item["score"]), reverse=True)
    if not ordered:
        return []

    best_score = ordered[0]["score"]
    best_kind = best_score["kind"]
    best_value = int(best_score["value"])
    for index, item in enumerate(ordered):
        score = item["score"]
        kind = score["kind"]
        value = int(score["value"])
        item["gapCp"] = None
        item["gapMate"] = None

        if index == 0:
            item["color"] = "green"
            item["relativeLabel"] = "الأفضل لهذه القطعة"
            item["relativeText"] = "أفضل نقلة لهذه القطعة ضمن التحليل الحالي."
        elif best_kind == kind == "cp":
            gap = max(0, best_value - value)
            item["gapCp"] = gap
            item["color"] = "blue" if gap <= 40 else "yellow" if gap <= 150 else "red"
            item["relativeLabel"] = f"−{gap} CP"
            item["relativeText"] = (
                f"تقييم هذه النقلة أقل من أفضل نتيجة لهذه القطعة بمقدار "
                f"{gap} سنتيبيدق (CP) في التحليل الحالي."
            )
        elif best_kind == kind == "mate" and ((best_value > 0) == (value > 0)):
            if best_value > 0:
                gap = max(0, value - best_value)
                item["relativeText"] = (
                    "المسافة إلى المات لصالحك مماثلة لأفضل خط مات لهذه القطعة."
                    if gap == 0 else
                    f"المات لصالحك أبعد بنحو {gap} نقلة من أفضل خط مات لهذه القطعة."
                )
                item["relativeLabel"] = "مسافة المات مماثلة" if gap == 0 else f"مات أبطأ بـ{gap}"
            else:
                gap = max(0, abs(best_value) - abs(value))
                item["relativeText"] = (
                    "مسافة المات ضدك مماثلة لأفضل خط مقاومة لهذه القطعة."
                    if gap == 0 else
                    f"هذا البديل يسمح بمات ضدك قبل أفضل خط مقاومة بنحو {gap} نقلة."
                )
                item["relativeLabel"] = "مسافة المات مماثلة" if gap == 0 else f"مات أسرع بـ{gap}"
            item["gapMate"] = gap
            item["color"] = "blue" if gap <= 1 else "yellow" if gap <= 3 else "red"
        elif best_kind == "mate" and best_value > 0 and kind == "cp":
            item["color"] = "yellow"
            item["relativeLabel"] = "لا يثبت المات"
            item["relativeText"] = (
                "أفضل خط لهذه القطعة يثبت ماتًا لصالحك؛ هذا البديل لا يثبت المات "
                "ضمن العمق الحالي. لا يُحوّل اختلاف نوع النتيجة إلى فارق CP."
            )
        elif kind == "mate" and value <= 0:
            item["color"] = "red"
            item["relativeLabel"] = "مات ضدك"
            item["relativeText"] = (
                "هذا الخط يؤدي إلى مات ضدك، بينما أفضل نتيجة لهذه القطعة لا تُظهر "
                "ماتًا ضدك. لا يُحوّل اختلاف نوع النتيجة إلى فارق CP."
            )
        else:
            item["color"] = "yellow"
            item["relativeLabel"] = "نتيجة مختلفة"
            item["relativeText"] = (
                "تختلف فئة نتيجة هذا الخط عن أفضل خط لهذه القطعة؛ "
                "لذلك لا يُعرض فرق رقمي بوحدة CP."
            )
    return ordered


def move_facts(pos: Position, move: tuple) -> str:
    frm, to, promo = move
    moving_piece = pos.board[frm]
    captured = pos.board[to]
    if moving_piece.upper() == "P" and to == pos.ep and captured == ".":
        captured = "p" if moving_piece.isupper() else "P"
    castle = moving_piece.upper() == "K" and abs(to - frm) == 2
    undo = pos.make_move(move)
    try:
        gives_check = pos.in_check()
        has_legal_reply = pos.has_legal_move()
    finally:
        pos.unmake_move(move, undo)

    facts = []
    if captured != ".":
        facts.append("تلتقط " + PIECE_AR.get(captured, "قطعة"))
    if promo:
        facts.append("ترقية البيدق إلى " + PIECE_AR.get(promo, "قطعة"))
    if castle:
        facts.append("تنفيذ التبييت")
    if gives_check:
        facts.append("كش مات" if not has_legal_reply else "إعطاء كش")
    elif not has_legal_reply:
        facts.append("التسبب في جمود")
    return "؛ ".join(facts) if facts else "لا توجد سمة تكتيكية مباشرة ضمن هذه الوقائع؛ الأفضلية هنا مستندة إلى تقييم المحرك وخطّه الرئيسي."

def parse_info_line(line: str) -> dict | None:
    tokens = line.strip().split()
    if len(tokens) < 6 or tokens[0] != "info" or "score" not in tokens:
        return None
    try:
        depth = int(tokens[tokens.index("depth") + 1]) if "depth" in tokens else 0
        multipv = int(tokens[tokens.index("multipv") + 1]) if "multipv" in tokens else 1
        score_at = tokens.index("score")
        kind = tokens[score_at + 1]
        if kind not in ("cp", "mate"):
            return None
        value = int(tokens[score_at + 2])
        pv_at = tokens.index("pv") if "pv" in tokens else len(tokens)
        pv = tokens[pv_at + 1:] if pv_at < len(tokens) else []
        return {"depth": depth, "multipv": multipv, "score": {"kind": kind, "value": value}, "pv": pv}
    except (ValueError, IndexError):
        return None


class EngineBridge:
    """Serialized UCI bridge with per-process output queues and search identities.

    Lock order: search_lock (outer lifecycle serialization), then write_lock,
    then state_lock. state_lock is never held while waiting on a queue or process.
    The stdout reader owns immutable (process, session_id, queue) references.
    """

    STOP_TIMEOUT = 2.0
    HANDSHAKE_TIMEOUT = 10.0
    SEARCH_TIMEOUT = 90.0

    def __init__(self, engine_path: Path | None = None):
        self.engine_path = engine_path or ROOT / "engine.py"
        self.process = None
        self.output_queue: queue.Queue = queue.Queue()
        self.search_lock = threading.Lock()
        self.write_lock = threading.Lock()
        self.state_lock = threading.Lock()
        self.generation = 0
        self.busy = False
        self.reader_thread = None
        self._session_counter = 0
        self.session = None
        self.active_search_id = None
        self._cancel_deadlines = {}
        self.request_search_ids = {}
        self.cancelled_request_ids = set()

    @staticmethod
    def _pump_stdout(proc, process_id: int, output_queue: queue.Queue):
        """Pump exactly one process into exactly one immutable session queue."""
        try:
            if proc.stdout is not None:
                for line in proc.stdout:
                    output_queue.put((process_id, line.rstrip("\r\n")))
        finally:
            output_queue.put((process_id, None))

    def _write(self, command: str, session=None):
        with self.write_lock:
            current = session or self.session
            if current is None:
                raise RuntimeError("UCI engine process is not running")
            proc = current["process"]
            if current is not self.session or proc.poll() is not None or proc.stdin is None:
                raise RuntimeError("UCI engine process is not running")
            try:
                proc.stdin.write(command + "\n")
                proc.stdin.flush()
            except (BrokenPipeError, OSError) as exc:
                raise RuntimeError("Failed to write to UCI engine") from exc

    def _next_line(self, session, timeout: float = 30.0) -> str:
        try:
            process_id, line = session["output_queue"].get(timeout=max(0.0, timeout))
        except queue.Empty as exc:
            raise TimeoutError("Timed out waiting for the UCI engine") from exc
        if process_id != session["process_id"]:
            raise RuntimeError("Discarded output from a different UCI process session")
        if line is None:
            raise RuntimeError("UCI engine stdout closed unexpectedly")
        return line

    def _wait_for(self, session, expected: str, deadline: float):
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"Timed out waiting for UCI {expected}")
            if self._next_line(session, remaining) == expected:
                return

    def _shutdown_session(self, session, graceful_timeout: float = 0.0):
        if session is None:
            return
        proc = session["process"]
        if proc.poll() is None and graceful_timeout > 0:
            try:
                proc.wait(timeout=graceful_timeout)
            except subprocess.TimeoutExpired:
                pass
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1.0)
            except (subprocess.TimeoutExpired, OSError):
                try:
                    proc.kill()
                    proc.wait(timeout=1.0)
                except (subprocess.TimeoutExpired, OSError):
                    pass
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            if pipe is not None:
                try:
                    pipe.close()
                except OSError:
                    pass
        reader = session.get("reader_thread")
        if reader is not None and reader is not threading.current_thread():
            reader.join(timeout=1.0)
        with self.state_lock:
            if self.session is session:
                self.session = None
                self.process = None
                self.output_queue = queue.Queue()
                self.reader_thread = None
            if self.active_search_id == session.get("active_search_id"):
                self.active_search_id = None
                self.busy = False

    def _ensure_started(self):
        session = self.session
        if session is not None and session["process"].poll() is None and session.get("ready"):
            return session
        if session is not None:
            self._shutdown_session(session)
        try:
            proc = subprocess.Popen(
                [sys.executable, "-u", str(self.engine_path)],
                cwd=str(ROOT),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                bufsize=1,
            )
        except OSError as exc:
            raise RuntimeError("Failed to start UCI engine process") from exc
        with self.state_lock:
            self._session_counter += 1
            process_id = self._session_counter
            output_queue = queue.Queue()
            session = {
                "process_id": process_id,
                "process": proc,
                "output_queue": output_queue,
                "ready": False,
                "reader_thread": None,
                "active_search_id": None,
            }
            self.session = session
            self.process = proc
            self.output_queue = output_queue
        reader = threading.Thread(
            target=self._pump_stdout,
            args=(proc, process_id, output_queue),
            name=f"uci-stdout-{process_id}",
            daemon=True,
        )
        session["reader_thread"] = reader
        self.reader_thread = reader
        reader.start()
        try:
            self._write("uci", session)
            self._wait_for(session, "uciok", time.monotonic() + self.HANDSHAKE_TIMEOUT)
            self._write("setoption name OwnBook value false", session)
            self._write("isready", session)
            self._wait_for(session, "readyok", time.monotonic() + self.HANDSHAKE_TIMEOUT)
            session["ready"] = True
            return session
        except Exception:
            self._shutdown_session(session)
            raise

    def _send_stop_if_active(self, search_id: int) -> bool:
        # Match the target while holding the same write/state lock order used
        # when a search is installed. A delayed cancellation cannot stop B.
        with self.write_lock:
            with self.state_lock:
                session = self.session
                if (
                    session is None
                    or not self.busy
                    or self.active_search_id != search_id
                    or session["process"].poll() is not None
                ):
                    return False
                proc = session["process"]
                try:
                    proc.stdin.write("stop\n")
                    proc.stdin.flush()
                except (BrokenPipeError, OSError):
                    return False
                session["active_search_id"] = search_id
                self._cancel_deadlines[search_id] = time.monotonic() + self.STOP_TIMEOUT
                return True

    def invalidate(self, search_id: int | None = None) -> int:
        """Invalidate current work, or only the explicitly named pending/active search."""
        with self.state_lock:
            if search_id is not None:
                # Generation is also assigned to searches waiting for search_lock
                # or process startup. A stale ID can never invalidate a newer one.
                if self.generation != search_id:
                    return self.generation
                self.generation += 1
                token = self.generation
                target = search_id if self.active_search_id == search_id else None
            else:
                self.generation += 1
                token = self.generation
                target = self.active_search_id
        if target is not None:
            self._send_stop_if_active(target)
        return token

    def _begin_client_request(self, client_id, request_id):
        if client_id is None and request_id is None:
            return self._begin_request(), None, False
        if not isinstance(client_id, str) or not client_id or len(client_id) > 128:
            raise ValueError("clientId must be a non-empty string of at most 128 characters")
        if isinstance(request_id, bool) or not isinstance(request_id, (int, str)) or str(request_id) == "":
            raise ValueError("requestId must be a non-empty integer or string")
        key = (client_id, str(request_id))
        with self.state_lock:
            # Cancellation may arrive before the analysis HTTP handler is
            # scheduled. Consume the tombstone without touching a newer search.
            if key in self.cancelled_request_ids:
                self.cancelled_request_ids.discard(key)
                return None, key, True
            self.generation += 1
            token = self.generation
            target = self.active_search_id
            self.request_search_ids[key] = token
        if target is not None:
            self._send_stop_if_active(target)
        return token, key, False

    def cancel_request(self, client_id, request_id):
        if not isinstance(client_id, str) or not client_id or len(client_id) > 128:
            raise ValueError("clientId is required to cancel a specific request")
        if isinstance(request_id, bool) or not isinstance(request_id, (int, str)) or str(request_id) == "":
            raise ValueError("requestId is required to cancel a specific request")
        key = (client_id, str(request_id))
        with self.state_lock:
            search_id = self.request_search_ids.get(key)
            generation = self.generation
            if search_id is None:
                self.cancelled_request_ids.add(key)
                if len(self.cancelled_request_ids) > 4096:
                    self.cancelled_request_ids.pop()
                return {"cancelled": True, "stale": False, "pending": True, "generation": generation}
        token = self.invalidate(search_id)
        return {"cancelled": token != generation, "stale": token == generation, "generation": token}

    def _begin_request(self) -> int:
        return self.invalidate()

    def token_is_current(self, token: int) -> bool:
        with self.state_lock:
            return token == self.generation

    def _run_search(
        self,
        fen: str,
        depth: int,
        searchmoves: list[str] | None,
        multipv: int,
        expected_token: int,
        position_command: str | None = None,
    ):
        with self.search_lock:
            with self.state_lock:
                if expected_token != self.generation:
                    return expected_token, {}, "0000"
            session = self._ensure_started()
            effective_mpv = max(1, min(64, multipv))
            go = f"go depth {depth}"
            if searchmoves is not None:
                go += " searchmoves " + " ".join(searchmoves)
            started = False
            try:
                with self.write_lock:
                    with self.state_lock:
                        if expected_token != self.generation:
                            return expected_token, {}, "0000"
                        if self.session is not session or session["process"].poll() is not None:
                            raise RuntimeError("UCI process session changed before search start")
                        self.busy = True
                        self.active_search_id = expected_token
                        session["active_search_id"] = expected_token
                        started = True
                    proc = session["process"]
                    proc.stdin.write(f"setoption name MultiPV value {effective_mpv}\n")
                    proc.stdin.write((position_command or ("position fen " + fen)) + "\n")
                    proc.stdin.write(go + "\n")
                    proc.stdin.flush()

                # Keep each depth's MultiPV lines together. Never combine an
                # updated line from depth d with another line from depth d-1.
                by_depth = {}
                last_completed_best = {}
                best_completed_depth = 0
                bestmove = None
                search_deadline = time.monotonic() + self.SEARCH_TIMEOUT
                while bestmove is None:
                    now = time.monotonic()
                    with self.state_lock:
                        cancelled = expected_token != self.generation
                        stop_deadline = self._cancel_deadlines.get(expected_token)
                    deadline = stop_deadline if stop_deadline is not None else search_deadline
                    remaining = deadline - now
                    if remaining <= 0:
                        if stop_deadline is not None and now >= stop_deadline:
                            self._shutdown_session(session)
                            if cancelled:
                                return expected_token, {}, "0000"
                            raise TimeoutError("UCI engine did not return bestmove after stop")
                        if self._send_stop_if_active(expected_token):
                            with self.state_lock:
                                stop_deadline = self._cancel_deadlines.get(expected_token)
                        else:
                            stop_deadline = time.monotonic() + self.STOP_TIMEOUT
                            with self.state_lock:
                                self._cancel_deadlines[expected_token] = stop_deadline
                        continue
                    try:
                        # Wake periodically so a STOP_TIMEOUT is not masked by a prior long queue wait.
                        line = self._next_line(session, min(remaining, 0.10))
                    except TimeoutError:
                        continue
                    if line.startswith("info "):
                        parsed = parse_info_line(line)
                        if parsed is not None and parsed["depth"] > 0 and 1 <= parsed["multipv"] <= effective_mpv:
                            depth_lines = by_depth.setdefault(parsed["depth"], {})
                            previous = depth_lines.get(parsed["multipv"])
                            if previous is None or parsed["depth"] >= previous["depth"]:
                                depth_lines[parsed["multipv"]] = parsed
                            required = set(range(1, effective_mpv + 1))
                            if set(depth_lines) == required and parsed["depth"] > best_completed_depth:
                                best_completed_depth = parsed["depth"]
                                last_completed_best = dict(depth_lines)
                    elif line.startswith("bestmove "):
                        parts = line.split()
                        bestmove = parts[1] if len(parts) > 1 else "0000"

                # UCI readyok is not proof that an earlier search has stopped.
                # bestmove is consumed first, then isready/readyok synchronizes.
                # Mark this session unavailable until post-search UCI
                # synchronization completes. A readyok timeout must not leave
                # a reusable session behind.
                session["ready"] = False
                self._write("isready", session)
                try:
                    self._wait_for(session, "readyok", time.monotonic() + self.HANDSHAKE_TIMEOUT)
                except TimeoutError:
                    # bestmove ended the search, but synchronization failed.
                    # Reap this exact session and preserve genuine 504 timeouts.
                    self._shutdown_session(session)
                    with self.state_lock:
                        cancelled = expected_token != self.generation
                    if cancelled:
                        return expected_token, {}, "0000"
                    raise
                session["ready"] = True
                selected = last_completed_best
                if selected:
                    return expected_token, selected, bestmove
                return expected_token, {}, bestmove
            except TimeoutError:
                raise
            except Exception:
                if self.session is session:
                    self._shutdown_session(session)
                with self.state_lock:
                    cancelled = expected_token != self.generation
                if cancelled:
                    return expected_token, {}, "0000"
                raise
            finally:
                if started:
                    with self.state_lock:
                        if self.active_search_id == expected_token:
                            self.active_search_id = None
                            self.busy = False
                        session["active_search_id"] = None
                        self._cancel_deadlines.pop(expected_token, None)

    def analyze_moves(self, fen: str, moves: list[tuple], depth: int, client_id=None, request_id=None) -> dict:
        token, request_key, cancelled = self._begin_client_request(client_id, request_id)
        if cancelled:
            return {"stale": True, "generation": self.generation}
        uci_moves = [move_to_uci(move) for move in moves]
        try:
            search_token, infos, bestmove = self._run_search(
                fen, depth, uci_moves, len(uci_moves), token
            )
        finally:
            if request_key is not None:
                with self.state_lock:
                    if self.request_search_ids.get(request_key) == token:
                        self.request_search_ids.pop(request_key, None)
        if search_token != token or not self.token_is_current(token):
            return {"stale": True, "generation": token}
        allowed = set(uci_moves)
        candidates = []
        pos = Position(fen, strict_fen=True)
        seen = set()
        for multipv in sorted(infos):
            info = infos[multipv]
            if not info["pv"]:
                continue
            first = info["pv"][0]
            if first not in allowed or first in seen:
                continue
            move = next((candidate for candidate in moves if move_to_uci(candidate) == first), None)
            if move is None:
                continue
            seen.add(first)
            score = info["score"]
            score_short = (
                f"M{int(score['value']):+d}" if score["kind"] == "mate"
                else f"{int(score['value']) / 100:+.2f}"
            )
            candidates.append({
                "uci": first,
                "from": first[:2],
                "to": first[2:4],
                "promotion": first[4:] if len(first) == 5 else None,
                "score": score,
                "scoreText": score_text(score),
                "scoreShort": score_short,
                "depth": info["depth"],
                "pv": info["pv"],
                "reason": move_facts(pos, move),
            })
        complete = (
            len(infos) == len(moves)
            and sorted(infos) == list(range(1, len(moves) + 1))
            and len(candidates) == len(moves)
            and len(seen) == len(moves)
        )
        # Never color/rank an incomplete or duplicate-root subset as a final
        # MultiPV comparison. The independent UCI bestmove remains available
        # to play mode when it is legal.
        candidates = classify_candidates(candidates) if complete else []
        selected_best = bestmove if bestmove in allowed else (candidates[0]["uci"] if candidates else None)
        return {
            "stale": False,
            "generation": token,
            "fen": fen,
            "depth": max((item["depth"] for item in infos.values()), default=0),
            "complete": complete,
            "bestmove": selected_best,
            "legalMoveCount": len(moves),
            "moves": candidates,
            "warning": None if complete else "لم تكتمل مجموعة MultiPV عند عمق واحد؛ النتائج المعروضة جزئية ولا تمثل تصنيفًا نهائيًا.",
        }

    def best_move(
        self,
        fen: str,
        depth: int = 4,
        client_id=None,
        request_id=None,
        moves: list[str] | None = None,
        start_fen: str | None = None,
    ) -> str | None:
        position_command = None
        if moves is not None:
            position_command = build_uci_position_command(
                start_fen or START_FEN,
                moves,
                expected_fen=fen,
            )
        token, request_key, cancelled = self._begin_client_request(client_id, request_id)
        if cancelled:
            raise StaleRequestError("Request was cancelled before it started")
        try:
            search_token, _infos, bestmove = self._run_search(
                fen, depth, None, 1, token, position_command=position_command
            )
        finally:
            if request_key is not None:
                with self.state_lock:
                    if self.request_search_ids.get(request_key) == token:
                        self.request_search_ids.pop(request_key, None)
        if search_token != token or not self.token_is_current(token):
            raise StaleRequestError("Search was superseded")
        return None if bestmove in ("0000", "(none)") else bestmove

    def close(self):
        # Invalidate first; if a search owns the protocol, it alone consumes
        # bestmove/readyok. Waiting for search_lock prevents a second reader.
        self.invalidate()
        with self.search_lock:
            with self.state_lock:
                session = self.session
            if session is None:
                return
            if session["process"].poll() is None:
                try:
                    self._write("quit", session)
                    session["process"].wait(timeout=2.0)
                except Exception:
                    pass
            self._shutdown_session(session)


class StaleRequestError(Exception):
    pass


ENGINE = EngineBridge()


def legal_payload(fen: str, square: str) -> dict:
    if not isinstance(fen, str) or not isinstance(square, str):
        raise ValueError("fen and from must be strings")
    pos, moves = legal_moves_for_square(fen, square)
    return {
        "fen": fen,
        "from": square,
        "moves": [{"uci": move_to_uci(m), "to": move_to_uci(m)[2:4]} for m in moves],
    }


def parse_request_depth(payload: dict, default: int = DEFAULT_DEPTH) -> int:
    if "depth" not in payload:
        return default
    raw = payload["depth"]
    if isinstance(raw, bool):
        raise ValueError("depth must be an integer or numeric string")
    if isinstance(raw, int):
        depth = raw
    elif isinstance(raw, str) and re.fullmatch(r"[0-9]+", raw.strip()):
        depth = int(raw.strip())
    else:
        raise ValueError("depth must be an integer or numeric string")
    if depth < 1 or depth > MAX_DEPTH:
        raise ValueError(f"Depth must be between 1 and {MAX_DEPTH}")
    return depth


def request_identity(payload: dict):
    client_id = payload.get("clientId")
    request_id = payload.get("requestId")
    if client_id is None and request_id is None:
        return None, None
    if not isinstance(client_id, str) or not client_id or len(client_id) > 128:
        raise ValueError("clientId must be a non-empty string of at most 128 characters")
    if isinstance(request_id, bool) or not isinstance(request_id, (int, str)) or str(request_id) == "":
        raise ValueError("requestId must be a non-empty integer or string")
    return client_id, request_id


def analyze_payload(payload: dict) -> dict:
    fen = payload.get("fen", START_FEN)
    square = payload.get("from", "")
    if not isinstance(fen, str) or not isinstance(square, str):
        raise ValueError("fen and from must be strings")
    depth = parse_request_depth(payload, DEFAULT_DEPTH)
    client_id, request_id = request_identity(payload)
    pos, moves = legal_moves_for_square(fen, square)
    if not moves:
        return {
            "stale": False, "fen": fen, "from": square, "depth": depth,
            "complete": True, "legalMoveCount": 0, "moves": [], "warning": None,
        }
    result = ENGINE.analyze_moves(fen, moves, depth, client_id=client_id, request_id=request_id)
    result["from"] = square
    return result


DRAW_MESSAGES = {
    "checkmate": "انتهت المباراة بكش مات",
    "stalemate": "تعادل بالجمود",
    "insufficient_material": "تعادل: لا توجد مادة كافية لإمكان المات",
    "fivefold_repetition": "تعادل تلقائي: تكررت الوضعية خمس مرات",
    "seventyfive_moves": "تعادل تلقائي: اكتملت 75 نقلة لكل لاعب دون أسر أو نقلة بيدق",
    "threefold_claim": "قُبلت مطالبة التعادل بسبب تكرار الوضعية ثلاث مرات",
    "fifty_move_claim": "قُبلت مطالبة التعادل وفق قاعدة الخمسين نقلة",
}


def automatic_game_status(pos: Position) -> str | None:
    """Return a mandatory game result, in checkmate-precedence order."""
    legal = pos.legal_moves()
    if not legal:
        return "checkmate" if pos.in_check() else "stalemate"
    if pos.is_insufficient_material():
        return "insufficient_material"
    if pos.repetition_count() >= 5:
        return "fivefold_repetition"
    if pos.halfmove >= 150:
        return "seventyfive_moves"
    return None


def draw_claim_options(pos: Position) -> dict:
    """Find claims available now or by declaring a specific next move."""
    if automatic_game_status(pos) is not None:
        return {
            "claimable": {"threefold": False, "fiftyMove": False},
            "claimMoves": {"threefold": [], "fiftyMove": []},
        }

    claimable = {
        "threefold": pos.repetition_count() >= 3,
        "fiftyMove": pos.halfmove >= 100,
    }
    claim_moves = {"threefold": [], "fiftyMove": []}
    if claimable["threefold"] and claimable["fiftyMove"]:
        return {"claimable": claimable, "claimMoves": claim_moves}

    for move in pos.legal_moves():
        uci = move_to_uci(move)
        undo = pos.make_move(move)
        try:
            # A declared move cannot claim a draw if it actually ends the
            # game (checkmate, stalemate, or an automatic draw) instead.
            if automatic_game_status(pos) is None:
                if not claimable["threefold"] and pos.repetition_count() >= 3:
                    claim_moves["threefold"].append(uci)
                if not claimable["fiftyMove"] and pos.halfmove >= 100:
                    claim_moves["fiftyMove"].append(uci)
        finally:
            pos.unmake_move(move, undo)

    return {"claimable": claimable, "claimMoves": claim_moves}


def _message_for_status(status: str | None) -> str | None:
    return DRAW_MESSAGES.get(status) if status else None


def _game_state_response(
    pos: Position, moves: list[str], status: str | None = None,
    start_fen: str = START_FEN,
) -> dict:
    if status is None:
        status = automatic_game_status(pos)
    options = draw_claim_options(pos) if status is None else {
        "claimable": {"threefold": False, "fiftyMove": False},
        "claimMoves": {"threefold": [], "fiftyMove": []},
    }
    return {
        "fen": pos.to_fen(),
        "startFen": start_fen,
        "moves": list(moves),
        "status": status,
        "message": _message_for_status(status),
        "halfmoveClock": pos.halfmove,
        "repetitionCount": pos.repetition_count(),
        "claimable": options["claimable"],
        "claimMoves": options["claimMoves"],
    }


def replay_game_history(moves, start_fen: str = START_FEN) -> tuple[Position, list[str]]:
    """Rebuild a game from its declared start position and complete UCI move list."""
    if not isinstance(start_fen, str):
        raise ValueError("startFen must be a FEN string")
    if not isinstance(moves, list):
        raise ValueError("moves must be an array containing the complete game history")
    if len(moves) > 2048:
        raise ValueError("Game history is too long")
    pos = Position(start_fen, strict_fen=True)
    normalized = []
    for index, uci in enumerate(moves):
        if not isinstance(uci, str) or not re.fullmatch(r"[a-h][1-8][a-h][1-8][qrbn]?", uci):
            raise ValueError(f"Invalid UCI move at history index {index}")
        if automatic_game_status(pos) is not None:
            raise ValueError("Game history contains moves after the game already ended")
        move = uci_to_move(pos, uci)
        if move is None:
            raise ValueError(f"Illegal UCI move at history index {index}: {uci}")
        normalized_uci = move_to_uci(move)
        pos.make_move(move)
        normalized.append(normalized_uci)
    return pos, normalized


def _validated_history_position(payload: dict) -> tuple[Position, list[str], str]:
    fen = payload.get("fen", START_FEN)
    start_fen = payload.get("startFen", START_FEN)
    if not isinstance(fen, str):
        raise ValueError("fen must be a string")
    if not isinstance(start_fen, str):
        raise ValueError("startFen must be a FEN string")
    pos, moves = replay_game_history(payload.get("moves", []), start_fen)
    if pos.to_fen() != fen:
        raise ValueError("FEN does not match the supplied complete move history")
    return pos, moves, start_fen


def game_state_payload(payload: dict) -> dict:
    pos, moves, start_fen = _validated_history_position(payload)
    claim = payload.get("claim")
    if claim is None:
        return _game_state_response(pos, moves, start_fen=start_fen)
    if not isinstance(claim, dict):
        raise ValueError("claim must be an object")
    return claim_draw_payload({
        "fen": pos.to_fen(),
        "startFen": start_fen,
        "moves": moves,
        "kind": claim.get("kind"),
        "intendedMove": claim.get("intendedMove"),
    })


def play_payload(payload: dict) -> dict:
    pos, moves, start_fen = _validated_history_position(payload)
    if payload.get("claim") is not None:
        restored_state = game_state_payload(payload)
        if restored_state.get("status") in ("threefold_claim", "fifty_move_claim"):
            raise ValueError("Game has already ended by a claimed draw")
    if automatic_game_status(pos) is not None:
        raise ValueError("Game has already ended")
    if pos.turn != "w":
        raise ValueError("وضع اللعب الحالي مخصص للاعب الأبيض ضد المحرك الأسود")

    uci = payload.get("move", "")
    if not isinstance(uci, str):
        raise ValueError("move must be a string")
    depth = parse_request_depth(payload, 4)
    client_id, request_id = request_identity(payload)
    move = uci_to_move(pos, uci)
    if move is None:
        raise ValueError("Illegal move")

    human_uci = move_to_uci(move)
    pos.make_move(move)
    moves.append(human_uci)
    status = automatic_game_status(pos)
    engine_move = None

    if status is None:
        engine_move = ENGINE.best_move(
            pos.to_fen(),
            depth=depth,
            client_id=client_id,
            request_id=request_id,
            moves=list(moves),
            start_fen=start_fen,
        )
        if not engine_move or engine_move == "0000":
            raise RuntimeError("Engine did not return a legal reply for a non-terminal position")
        reply = uci_to_move(pos, engine_move)
        if reply is None:
            raise RuntimeError("Engine returned a move that is not legal in the current position")
        engine_uci = move_to_uci(reply)
        pos.make_move(reply)
        moves.append(engine_uci)
        status = automatic_game_status(pos)

    response = _game_state_response(pos, moves, status, start_fen)
    response.update({"humanMove": human_uci, "engineMove": engine_move})
    return response


def claim_draw_payload(payload: dict) -> dict:
    pos, moves, start_fen = _validated_history_position(payload)
    if automatic_game_status(pos) is not None:
        raise ValueError("Game has already ended")
    if pos.turn != "w":
        raise ValueError("مطالبة التعادل متاحة للاعب الأبيض عند حلول دوره")

    kind = payload.get("kind")
    if kind not in ("threefold", "fiftyMove"):
        raise ValueError("kind must be 'threefold' or 'fiftyMove'")
    intended = payload.get("intendedMove")
    available = pos.repetition_count() >= 3 if kind == "threefold" else pos.halfmove >= 100

    if intended is not None:
        if not isinstance(intended, str):
            raise ValueError("intendedMove must be a UCI string")
        move = uci_to_move(pos, intended)
        if move is None:
            raise ValueError("Illegal intended move")
        undo = pos.make_move(move)
        try:
            if automatic_game_status(pos) is None:
                available = (
                    pos.repetition_count() >= 3
                    if kind == "threefold"
                    else pos.halfmove >= 100
                )
            else:
                available = False
        finally:
            pos.unmake_move(move, undo)

    if not available:
        raise ValueError("لا تتوفر شروط المطالبة بهذا التعادل في الوضعية الحالية")

    status = "threefold_claim" if kind == "threefold" else "fifty_move_claim"
    response = _game_state_response(pos, moves, status, start_fen)
    response["claim"] = {"kind": kind, "intendedMove": intended}
    response["claimedByIntendedMove"] = intended is not None
    return response


class Handler(BaseHTTPRequestHandler):
    server_version = "PyChessEducationalArrows/0.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("[PyChess MVP] " + (fmt % args) + "\n")

    def _send(self, status: int, body: bytes, content_type: str):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, data: dict):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    @staticmethod
    def _local_authority(value: str, required_port: int) -> bool:
        try:
            parsed = urlsplit("//" + value)
            return (
                parsed.hostname in ("127.0.0.1", "localhost")
                and parsed.port == required_port
                and parsed.username is None
                and parsed.password is None
                and parsed.path == ""
                and parsed.query == ""
                and parsed.fragment == ""
            )
        except ValueError:
            return False

    def _local_headers_allowed(self) -> bool:
        required_port = int(self.server.server_address[1])
        if not self._local_authority(self.headers.get("Host", ""), required_port):
            return False
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        try:
            parsed = urlsplit(origin)
            return (
                parsed.scheme == "http"
                and parsed.hostname in ("127.0.0.1", "localhost")
                and parsed.port == required_port
                and parsed.username is None
                and parsed.password is None
                and parsed.path in ("", "/")
                and parsed.query == ""
                and parsed.fragment == ""
            )
        except ValueError:
            return False

    def do_GET(self):
        path = urlparse(self.path).path
        if not self._local_headers_allowed():
            self._json(403, {"error": "Host or Origin is not permitted"})
            return
        static = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/app.js": ("app.js", "text/javascript; charset=utf-8"),
            "/style.css": ("style.css", "text/css; charset=utf-8"),
        }
        if path == "/api/health":
            self._json(200, {"ok": True, "engine": "PyChess UCI", "source": "repository snapshot v5.4.5"})
            return
        if path not in static:
            self._json(404, {"error": "Not found"})
            return
        name, content_type = static[path]
        file_path = WEB_ROOT / name
        if not file_path.is_file():
            self._json(404, {"error": "Static file missing"})
            return
        self._send(200, file_path.read_bytes(), content_type)

    def do_POST(self):
        path = urlparse(self.path).path
        if path not in ("/api/legal", "/api/analyze", "/api/play", "/api/claim", "/api/game-state", "/api/cancel"):
            self._json(404, {"error": "Not found"})
            return
        if not self._local_headers_allowed():
            self._json(403, {"error": "Host or Origin is not permitted"})
            return
        if self.headers.get_content_type() != "application/json":
            self._json(415, {"error": "Content-Type must be application/json"})
            return
        raw_length = self.headers.get("Content-Length")
        if raw_length is None or re.fullmatch(r"[0-9]+", raw_length) is None:
            self._json(400, {"error": "Invalid request size"})
            return
        length = int(raw_length)
        if length > MAX_REQUEST_BYTES:
            self._json(413, {"error": "Request body is too large"})
            return
        if length < 1:
            self._json(400, {"error": "Invalid request size"})
            return
        try:
            raw_body = self.rfile.read(length)
            if len(raw_body) != length:
                raise ValueError("Incomplete request body")
            payload = json.loads(raw_body.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("JSON body must be an object")
            if path == "/api/cancel":
                client_id, request_id = request_identity(payload)
                if client_id is None or request_id is None:
                    raise ValueError("clientId and requestId are required")
                self._json(200, ENGINE.cancel_request(client_id, request_id))
            elif path == "/api/legal":
                self._json(200, legal_payload(payload.get("fen", START_FEN), payload.get("from", "")))
            elif path == "/api/analyze":
                result = analyze_payload(payload)
                self._json(409 if result.get("stale") else 200, result)
            elif path == "/api/game-state":
                self._json(200, game_state_payload(payload))
            elif path == "/api/claim":
                self._json(200, claim_draw_payload(payload))
            else:
                self._json(200, play_payload(payload))
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
        except StaleRequestError as exc:
            self._json(409, {"stale": True, "error": str(exc)})
        except TimeoutError as exc:
            self._json(504, {"error": str(exc)})
        except Exception as exc:
            self._json(502, {"error": "Engine/API failure", "detail": str(exc)})


def main():
    import argparse
    parser = argparse.ArgumentParser(description="PyChess Educational Arrows MVP")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if args.host not in ("127.0.0.1", "localhost"):
        parser.error("For safety, the MVP server only binds to localhost")
    import signal
    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"PyChess Educational Arrows: http://{args.host}:{args.port}", flush=True)

    previous_sigterm = signal.getsignal(signal.SIGTERM)

    def request_shutdown(_signum, _frame):
        # serve_forever() owns the main thread; shutdown() must run elsewhere.
        threading.Thread(
            target=httpd.shutdown,
            name="pychess-http-shutdown",
            daemon=True,
        ).start()

    signal.signal(signal.SIGTERM, request_shutdown)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        ENGINE.close()
        signal.signal(signal.SIGTERM, previous_sigterm)


if __name__ == "__main__":
    main()
