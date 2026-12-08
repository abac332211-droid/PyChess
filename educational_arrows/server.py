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
from urllib.parse import urlparse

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
        facts.append("إعطاء كش")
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
    """Serialized UCI bridge with per-process sessions and identity-safe cancellation."""

    SEARCH_TIMEOUT = 90.0
    STOP_TIMEOUT = 2.5
    HANDSHAKE_TIMEOUT = 8.0
    READY_TIMEOUT = 3.0

    def __init__(self, engine_path: Path | None = None):
        self.engine_path = engine_path or ROOT / "engine.py"
        self.search_lock = threading.Lock()
        self.write_lock = threading.Lock()
        self.state_lock = threading.Lock()
        self.generation = 0
        self._session_seq = 0
        self._search_seq = 0
        self.session = None
        self.active_search_id = None
        self.active_token = None
        self.active_state = None
        self.reader_thread = None

    @property
    def process(self):
        return self.session["process"] if self.session else None

    @property
    def output_queue(self):
        return self.session["output_queue"] if self.session else None

    @property
    def busy(self):
        with self.state_lock:
            return self.active_search_id is not None

    @staticmethod
    def _pump_stdout(proc, output_queue, session_id):
        """Reader owns the immutable queue passed for this exact process."""
        try:
            for line in proc.stdout:
                output_queue.put(line.rstrip("\r\n"))
        finally:
            output_queue.put(None)

    def _next_line(self, session, timeout: float = 30.0) -> str:
        try:
            line = session["output_queue"].get(timeout=timeout)
        except queue.Empty as exc:
            raise TimeoutError("Timed out waiting for the UCI engine") from exc
        if line is None:
            raise RuntimeError(f"UCI process session {session['id']} exited")
        return line

    def _write(self, session, command: str):
        # Global lock order: write_lock, then state_lock. No path nests them in reverse.
        with self.write_lock:
            with self.state_lock:
                proc = session["process"]
                if (
                    self.session is not session
                    or session["dead"]
                    or proc.poll() is not None
                    or proc.stdin is None
                ):
                    raise RuntimeError("UCI engine session is no longer current")
                proc.stdin.write(command + "\n")
                proc.stdin.flush()

    def _wait_for(self, session, expected: str, timeout: float):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            line = self._next_line(session, max(0.05, deadline - time.monotonic()))
            if line == expected:
                return
        raise TimeoutError(f"Timed out waiting for UCI {expected}")

    def _terminate_session(self, session, force: bool = False):
        if session is None:
            return
        proc = session["process"]
        with self.write_lock:
            with self.state_lock:
                session["dead"] = True
                if self.session is session:
                    self.session = None
                if self.active_search_id is not None and session["id"] == session["active_session_id"]:
                    self.active_search_id = None
                    self.active_token = None
                    self.active_state = None
        if proc.poll() is None:
            try:
                if force:
                    proc.kill()
                else:
                    proc.terminate()
                proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    pass
            except ProcessLookupError:
                pass
        for stream in (proc.stdin, proc.stdout):
            try:
                if stream:
                    stream.close()
            except OSError:
                pass
        reader = session.get("reader_thread")
        if reader and reader is not threading.current_thread():
            reader.join(timeout=1.0)

    def _ensure_started(self):
        with self.state_lock:
            session = self.session
            if (
                session is not None
                and session["ready"]
                and not session["dead"]
                and session["process"].poll() is None
                and session["reader_thread"].is_alive()
            ):
                return session

        if session is not None:
            self._terminate_session(session, force=True)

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
        output_queue = queue.Queue()
        with self.state_lock:
            self._session_seq += 1
            session = {
                "id": self._session_seq,
                "process": proc,
                "output_queue": output_queue,
                "reader_thread": None,
                "ready": False,
                "dead": False,
                "active_session_id": None,
            }
            self.session = session
        reader = threading.Thread(
            target=self._pump_stdout,
            args=(proc, output_queue, session["id"]),
            daemon=True,
            name=f"PyChess-UCI-reader-{session['id']}",
        )
        session["reader_thread"] = reader
        self.reader_thread = reader
        reader.start()
        try:
            self._write(session, "uci")
            self._wait_for(session, "uciok", self.HANDSHAKE_TIMEOUT)
            self._write(session, "setoption name OwnBook value false")
            self._write(session, "isready")
            self._wait_for(session, "readyok", self.HANDSHAKE_TIMEOUT)
            with self.state_lock:
                if self.session is not session or session["dead"] or proc.poll() is not None:
                    raise RuntimeError("UCI process exited during handshake")
                session["ready"] = True
            return session
        except Exception:
            self._terminate_session(session, force=True)
            raise

    def _send_stop_if_current(self, search_id, token):
        if search_id is None:
            return False
        with self.write_lock:
            with self.state_lock:
                session = self.session
                if (
                    session is None
                    or self.active_search_id != search_id
                    or self.active_token != token
                    or self.active_state not in ("running", "stopping")
                    or session["dead"]
                    or session["process"].poll() is not None
                ):
                    return False
                if self.active_state == "stopping":
                    return True
                self.active_state = "stopping"
                session["stop_requested_at"] = time.monotonic()
                session["process"].stdin.write("stop\\n")
                session["process"].stdin.flush()
                return True

    def invalidate(self) -> int:
        with self.state_lock:
            self.generation += 1
            token = self.generation
            search_id = self.active_search_id
            active_token = self.active_token
        if search_id is not None:
            self._send_stop_if_current(search_id, active_token)
        return token

    def _begin_request(self) -> int:
        return self.invalidate()

    def token_is_current(self, token: int) -> bool:
        with self.state_lock:
            return token == self.generation

    def _active_stop_time(self, search_id, token):
        with self.state_lock:
            if self.active_search_id != search_id or self.active_token != token:
                return None
            session = self.session
            return session.get("stop_requested_at") if session else None

    def _finish_active(self, search_id, token):
        with self.state_lock:
            if self.active_search_id == search_id and self.active_token == token:
                self.active_search_id = None
                self.active_token = None
                self.active_state = None

    def _run_search(self, fen: str, depth: int, searchmoves: list[str] | None,
                    multipv: int, expected_token: int):
        with self.search_lock:
            if not self.token_is_current(expected_token):
                return expected_token, {}, "0000"

            session = self._ensure_started()
            effective_mpv = max(1, min(64, int(multipv)))
            go = f"go depth {depth}"
            if searchmoves is not None:
                go += " searchmoves " + " ".join(searchmoves)

            with self.write_lock:
                with self.state_lock:
                    if (
                        expected_token != self.generation
                        or self.session is not session
                        or not session["ready"]
                        or session["dead"]
                        or session["process"].poll() is not None
                    ):
                        return expected_token, {}, "0000"
                    self._search_seq += 1
                    search_id = f"{session['id']}:{self._search_seq}"
                    session["active_session_id"] = session["id"]
                    session.pop("stop_requested_at", None)
                    session["ready"] = False
                    self.active_search_id = search_id
                    self.active_token = expected_token
                    self.active_state = "running"
                    proc = session["process"]
                    proc.stdin.write(f"setoption name MultiPV value {effective_mpv}\\n")
                    proc.stdin.write("position fen " + fen + "\n")
                    proc.stdin.write(go + "\n")
                    proc.stdin.flush()

            by_depth = {}
            bestmove = None
            search_deadline = time.monotonic() + self.SEARCH_TIMEOUT
            timed_out = False
            try:
                while bestmove is None:
                    now = time.monotonic()
                    stop_at = self._active_stop_time(search_id, expected_token)
                    if now >= search_deadline and stop_at is None:
                        self._send_stop_if_current(search_id, expected_token)
                        timed_out = True
                        stop_at = self._active_stop_time(search_id, expected_token)
                    if stop_at is not None and now - stop_at >= self.STOP_TIMEOUT:
                        self._terminate_session(session, force=True)
                        raise TimeoutError("UCI engine did not return bestmove after stop")
                    wait = 0.2
                    if stop_at is None:
                        wait = min(wait, max(0.05, search_deadline - now))
                    else:
                        wait = min(wait, max(0.05, stop_at + self.STOP_TIMEOUT - now))
                    try:
                        line = self._next_line(session, wait)
                    except TimeoutError:
                        continue
                    if line.startswith("info "):
                        parsed = parse_info_line(line)
                        if parsed and parsed["depth"] > 0 and 1 <= parsed["multipv"] <= effective_mpv:
                            by_depth.setdefault(parsed["depth"], {})[parsed["multipv"]] = parsed
                    elif line.startswith("bestmove "):
                        parts = line.split()
                        bestmove = parts[1] if len(parts) > 1 else "0000"

                self._finish_active(search_id, expected_token)
                # bestmove, not readyok, is the proof that the previous search ended.
                try:
                    self._write(session, "isready")
                    self._wait_for(session, "readyok", self.READY_TIMEOUT)
                    with self.state_lock:
                        if self.session is session and not session["dead"] and session["process"].poll() is None:
                            session["ready"] = True
                except Exception:
                    self._terminate_session(session, force=True)
                    raise
                if timed_out:
                    raise TimeoutError("UCI search exceeded its time limit")
                return expected_token, by_depth, bestmove
            except TimeoutError:
                self._finish_active(search_id, expected_token)
                raise
            except Exception:
                self._finish_active(search_id, expected_token)
                if self.session is session:
                    self._terminate_session(session, force=True)
                raise

    @staticmethod
    def _complete_depth(by_depth, effective_mpv, allowed):
        required = set(range(1, effective_mpv + 1))
        for depth in sorted(by_depth, reverse=True):
            lines = by_depth[depth]
            if set(lines) != required:
                continue
            ordered = [lines[index] for index in range(1, effective_mpv + 1)]
            roots = [line["pv"][0] for line in ordered if line.get("pv")]
            if len(roots) != effective_mpv or len(set(roots)) != effective_mpv:
                continue
            if allowed is not None and any(root not in allowed for root in roots):
                continue
            return depth, ordered
        return None, []

    def analyze_moves(self, fen: str, moves: list[tuple], depth: int) -> dict:
        token = self._begin_request()
        uci_moves = [move_to_uci(move) for move in moves]
        effective_mpv = min(64, len(uci_moves))
        search_token, by_depth, bestmove = self._run_search(
            fen, depth, uci_moves, effective_mpv, token
        )
        if search_token != token or not self.token_is_current(token):
            return {"stale": True, "generation": token}

        selected_depth, infos = self._complete_depth(by_depth, effective_mpv, set(uci_moves))
        complete = selected_depth is not None and effective_mpv == len(uci_moves)
        if not complete:
            return {
                "stale": False,
                "generation": token,
                "fen": fen,
                "depth": selected_depth or 0,
                "complete": False,
                "legalMoveCount": len(moves),
                "moves": [],
                "warning": "لم يكتمل عمق MultiPV لجميع النقلات القانونية لهذه القطعة؛ لم تُعرض أسهم أو أفضلية جزئية.",
            }

        pos = Position(fen, strict_fen=True)
        candidates = []
        for info in infos:
            first = info["pv"][0]
            move = next((candidate for candidate in moves if move_to_uci(candidate) == first), None)
            if move is None:
                return {
                    "stale": False, "generation": token, "fen": fen,
                    "depth": selected_depth, "complete": False,
                    "legalMoveCount": len(moves), "moves": [],
                    "warning": "رفض الخادم خط MultiPV لا يطابق نقلة جذر قانونية.",
                }
            candidates.append({
                "uci": first,
                "from": first[:2],
                "to": first[2:4],
                "promotion": first[4:] if len(first) == 5 else None,
                "score": info["score"],
                "scoreText": score_text(info["score"]),
                "scoreShort": self._score_short(info["score"]),
                "depth": selected_depth,
                "pv": info["pv"],
                "reason": move_facts(pos, move),
            })
        candidates = classify_candidates(candidates)
        return {
            "stale": False,
            "generation": token,
            "fen": fen,
            "depth": selected_depth,
            "complete": True,
            "bestmove": bestmove if bestmove in set(uci_moves) else candidates[0]["uci"],
            "legalMoveCount": len(moves),
            "moves": candidates,
            "warning": None,
        }

    @staticmethod
    def _score_short(score):
        value = int(score.get("value", 0))
        if score.get("kind") == "mate":
            return f"M{value:+d}" if value else "M0"
        return f"{value / 100:+.2f}"

    def best_move(self, fen: str, depth: int = 4) -> str | None:
        token = self._begin_request()
        search_token, by_depth, bestmove = self._run_search(fen, depth, None, 1, token)
        if search_token != token or not self.token_is_current(token):
            return None
        selected_depth, infos = self._complete_depth(by_depth, 1, None)
        if selected_depth is None or not infos or not infos[0].get("pv"):
            return None
        candidate = infos[0]["pv"][0]
        return candidate if bestmove in (candidate, "0000", "(none)") else candidate

    def close(self):
        # Invalidate first; the active search thread consumes its own bestmove.
        self.invalidate()
        with self.search_lock:
            with self.state_lock:
                session = self.session
            if session is None:
                return
            try:
                if session["ready"] and session["process"].poll() is None:
                    self._write(session, "quit")
                    session["process"].wait(timeout=2.0)
            except Exception:
                pass
            finally:
                self._terminate_session(session, force=session["process"].poll() is None)



ENGINE = EngineBridge()


def legal_payload(fen: str, square: str) -> dict:
    pos, moves = legal_moves_for_square(fen, square)
    return {
        "fen": fen,
        "from": square,
        "moves": [{"uci": move_to_uci(m), "to": move_to_uci(m)[2:4]} for m in moves],
    }


def analyze_payload(payload: dict) -> dict:
    fen = str(payload.get("fen", START_FEN))
    square = str(payload.get("from", ""))
    depth = int(payload.get("depth", DEFAULT_DEPTH))
    if depth < 1 or depth > MAX_DEPTH:
        raise ValueError(f"Depth must be between 1 and {MAX_DEPTH}")
    pos, moves = legal_moves_for_square(fen, square)
    if not moves:
        return {
            "stale": False, "fen": fen, "from": square, "depth": depth,
            "complete": True, "legalMoveCount": 0, "moves": [], "warning": None,
        }
    result = ENGINE.analyze_moves(fen, moves, depth)
    result["from"] = square
    return result


def play_payload(payload: dict) -> dict:
    fen = str(payload.get("fen", START_FEN))
    uci = str(payload.get("move", ""))
    depth = int(payload.get("depth", 4))
    if depth < 1 or depth > MAX_DEPTH:
        raise ValueError(f"Depth must be between 1 and {MAX_DEPTH}")
    ENGINE.invalidate()
    pos = Position(fen, strict_fen=True)
    if pos.turn != "w":
        raise ValueError("وضع اللعب الحالي مخصص للاعب الأبيض ضد المحرك الأسود")
    move = uci_to_move(pos, uci)
    if move is None:
        raise ValueError("Illegal move")
    pos.make_move(move)
    human_fen = pos.to_fen()
    engine_move = None
    status = None
    legal = pos.legal_moves()
    if not legal:
        status = "checkmate" if pos.in_check() else "stalemate"
    else:
        engine_move = ENGINE.best_move(human_fen, depth=depth)
        if engine_move:
            reply = uci_to_move(pos, engine_move)
            if reply is None:
                raise RuntimeError("Engine returned a move that is not legal in the current position")
            pos.make_move(reply)
            after = pos.legal_moves()
            if not after:
                status = "checkmate" if pos.in_check() else "stalemate"
    return {
        "fen": pos.to_fen(),
        "humanMove": uci,
        "engineMove": engine_move,
        "status": status,
        "message": "انتهت المباراة بكش مات" if status == "checkmate" else "وصلت المباراة إلى جمود" if status == "stalemate" else None,
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "PyChessEducationalArrows/0.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("[PyChess MVP] " + (fmt % args) + "\n")

    def _send(self, status: int, body: bytes, content_type: str):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, data: dict):
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):
        path = urlparse(self.path).path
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
        if path not in ("/api/legal", "/api/analyze", "/api/play", "/api/cancel"):
            self._json(404, {"error": "Not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 1 or length > MAX_REQUEST_BYTES:
                raise ValueError("Invalid request size")
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("JSON body must be an object")
            if path == "/api/cancel":
                self._json(200, {"cancelled": True, "generation": ENGINE.invalidate()})
            elif path == "/api/legal":
                ENGINE.invalidate()
                self._json(200, legal_payload(str(payload.get("fen", START_FEN)), str(payload.get("from", ""))))
            elif path == "/api/analyze":
                result = analyze_payload(payload)
                self._json(409 if result.get("stale") else 200, result)
            else:
                self._json(200, play_payload(payload))
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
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
    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"PyChess Educational Arrows: http://{args.host}:{args.port}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        ENGINE.close()


if __name__ == "__main__":
    main()
