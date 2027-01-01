#!/usr/bin/env python3
"""Local PyChess Educational Arrows MVP (standard-library HTTP server)."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, urlsplit

LOGGER = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[1]
WEB_ROOT = ROOT / "web"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pychess_engine.position import Position, clone_position, move_to_uci, uci_to_move
from educational_arrows.explain import build_move_explanation

START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
SQUARE_RE = re.compile(r"^[a-h][1-8]$")
MAX_REQUEST_BYTES = 32768
MAX_ACTIVE_HTTP_REQUESTS = 16
MAX_GAME_HISTORY_PLY = 2048
MAX_GAME_SESSIONS = 256
DEFAULT_DEPTH = 3
MAX_DEPTH = 8
MAX_BEST_MOVE_COMPARISON_LINES = 2
DEFAULT_OPPONENT_LEVEL = 3
# Level 3 retains current play depth 3; higher search budgets are explicit choices.
OPPONENT_PROFILES = {
    1: {"name": "beginner", "depth": 2, "multipv": 5, "max_loss_cp": 300, "mate_slack": 4},
    2: {"name": "easy", "depth": 3, "multipv": 4, "max_loss_cp": 160, "mate_slack": 3},
    3: {"name": "medium", "depth": 3, "multipv": 1, "max_loss_cp": 0, "mate_slack": 0},
    4: {"name": "advanced", "depth": 4, "multipv": 2, "max_loss_cp": 30, "mate_slack": 1},
    5: {"name": "expert", "depth": 5, "multipv": 1, "max_loss_cp": 0, "mate_slack": 0},
}


def build_uci_position_command(
    start_fen: str,
    moves: list[str],
    expected_fen: str | None = None,
) -> str:
    """Build a UCI position command from a declared origin and validated history."""
    if not isinstance(start_fen, str) or not start_fen or len(start_fen) > 160:
        raise ValueError("startFen must be a non-empty FEN string of at most 160 characters")
    if not isinstance(moves, list) or len(moves) > MAX_GAME_HISTORY_PLY:
        raise ValueError(
            f"moves must be a complete UCI history of at most {MAX_GAME_HISTORY_PLY} plies"
        )

    position = Position(start_fen, strict_fen=True)
    initial_fields = position.to_fen().split()
    normalized = []
    for index, token in enumerate(moves):
        if not isinstance(token, str) or re.fullmatch(r"[a-h][1-8][a-h][1-8][qrbn]?", token) is None:
            raise ValueError(f"Invalid UCI move at history index {index}")
        if position.automatic_draw_status() is not None:
            raise ValueError("Game history contains moves after the game already ended")
        move = uci_to_move(position, token)
        if move is None:
            raise ValueError(f"Illegal UCI move at history index {index}: {token}")
        normalized.append(move_to_uci(move))
        position.make_move(move)

    if expected_fen is not None and position.to_fen() != expected_fen:
        raise ValueError("FEN does not match the supplied complete move history")

    command = "position fen " + " ".join(initial_fields)
    if normalized:
        command += " moves " + " ".join(normalized)
    return command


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
    raw_value = score.get("value")
    if not isinstance(raw_value, int) or isinstance(raw_value, bool):
        raise ValueError("UCI score value must be an integer")
    value = raw_value
    if kind == "mate":
        if value == 0:
            raise ValueError("Ambiguous mate score 0 cannot be ranked")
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
            return f"مات لصالح صاحب الدور خلال {value} نقلة"
        if value == 0:
            return "نتيجة مات غير حاسمة (0)"
        return f"مات ضد صاحب الدور خلال {abs(value)} نقلة"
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
                    "المسافة إلى المات لصالح صاحب الدور مماثلة لأفضل خط مات لهذه القطعة."
                    if gap == 0 else
                    f"المات لصالح صاحب الدور أبعد بنحو {gap} نقلة من أفضل خط مات لهذه القطعة."
                )
                item["relativeLabel"] = "مسافة المات مماثلة" if gap == 0 else f"مات أبطأ بـ{gap}"
            else:
                gap = max(0, abs(best_value) - abs(value))
                item["relativeText"] = (
                    "مسافة المات ضد صاحب الدور مماثلة لأفضل خط مقاومة لهذه القطعة."
                    if gap == 0 else
                    f"هذا البديل يسمح بمات ضد صاحب الدور قبل أفضل خط مقاومة بنحو {gap} نقلة."
                )
                item["relativeLabel"] = "مسافة المات مماثلة" if gap == 0 else f"مات أسرع بـ{gap}"
            item["gapMate"] = gap
            item["color"] = "blue" if gap <= 1 else "yellow" if gap <= 3 else "red"
        elif best_kind == "mate" and best_value > 0 and kind == "cp":
            item["color"] = "yellow"
            item["relativeLabel"] = "لا يثبت المات"
            item["relativeText"] = (
                "أفضل خط لهذه القطعة يثبت ماتًا لصالح صاحب الدور؛ هذا البديل لا يثبت المات "
                "ضمن العمق الحالي. لا يُحوّل اختلاف نوع النتيجة إلى فارق CP."
            )
        elif kind == "mate" and value < 0:
            item["color"] = "red"
            item["relativeLabel"] = "مات ضد صاحب الدور"
            item["relativeText"] = (
                "هذا الخط يؤدي إلى مات ضد صاحب الدور، بينما أفضل نتيجة لهذه القطعة لا تُظهر "
                "ماتًا ضد صاحب الدور. لا يُحوّل اختلاف نوع النتيجة إلى فارق CP."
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
    if not isinstance(move, tuple) or move not in pos.legal_moves():
        raise ValueError("Move facts require a legal move in the supplied position")
    frm, to, promo = move
    moving_piece = pos.board[frm]
    captured = pos.board[to]
    capture_square = to
    is_en_passant = (
        moving_piece.upper() == "P" and to == pos.ep and captured == "."
    )
    if is_en_passant:
        capture_square = to + (8 if moving_piece.isupper() else -8)
        captured = pos.board[capture_square]

    castle = moving_piece.upper() == "K" and abs(to - frm) == 2
    undo = pos.make_move(move)
    try:
        gives_check = pos.in_check()
        terminal_status = pos.automatic_draw_status()
    finally:
        pos.unmake_move(move, undo)

    facts = []
    if captured != ".":
        if is_en_passant:
            facts.append(
                "تلتقط " + PIECE_AR.get(captured, "بيدق")
                + " بالتجاوز من " + move_square_name(capture_square)
                + " إلى " + move_square_name(to)
            )
        else:
            facts.append(
                "تلتقط " + PIECE_AR.get(captured, "قطعة")
                + " على المربع " + move_square_name(to)
            )
    if promo:
        facts.append("ترقية البيدق إلى " + PIECE_AR.get(promo, "قطعة"))
    if castle:
        facts.append("تنفيذ التبييت")
    if terminal_status == "checkmate":
        facts.append("كش مات")
    elif gives_check:
        facts.append("إعطاء كش")
    if terminal_status == "stalemate":
        facts.append("التسبب في جمود")
    elif terminal_status in ("dead_position", "fivefold_repetition", "seventyfive_moves"):
        draw_facts = {
            "dead_position": "تعادل تلقائي؛ وضعية ميتة بحسب كاشف المحرك",
            "fivefold_repetition": "تعادل تلقائي بالتكرار الخماسي",
            "seventyfive_moves": "تعادل تلقائي بقاعدة الخمس والسبعين نقلة",
        }
        facts.append(draw_facts[terminal_status])
    return "؛ ".join(facts) if facts else (
        "لم تثبت الوقائع القانونية المباشرة سمة تكتيكية محددة لهذه النقلة؛ "
        "ولا يكفي تقييم المحرك أو الخط الرئيسي وحدهما لإسناد سبب تكتيكي أو استراتيجي."
    )


def move_square_name(square: int) -> str:
    """Return algebraic notation for an engine-square index."""
    if isinstance(square, bool) or not isinstance(square, int) or not 0 <= square < 64:
        raise ValueError("Invalid board square")
    return chr(ord("a") + square % 8) + str(8 - square // 8)

def parse_info_line(line: str) -> dict | None:
    tokens = line.strip().split()
    if (
        len(tokens) < 6
        or tokens[0] != "info"
        or tokens[1] == "string"
        or "score" not in tokens
    ):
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

        def optional_nonnegative_int(name: str) -> int | None:
            if name not in tokens:
                return None
            try:
                parsed = int(tokens[tokens.index(name) + 1])
            except (ValueError, IndexError):
                return None
            return parsed if parsed >= 0 else None

        return {
            "depth": depth,
            "multipv": multipv,
            "score": {"kind": kind, "value": value},
            "nodes": optional_nonnegative_int("nodes"),
            "nps": optional_nonnegative_int("nps"),
            "engineTimeMs": optional_nonnegative_int("time"),
            "pv": pv,
        }
    except (ValueError, IndexError):
        return None


class SearchInfoMap(dict):
    """Mapping of MultiPV lines with per-search bridge telemetry attached."""

    def __init__(self, *args, telemetry=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.telemetry = telemetry or {}


class ProcessTerminationError(RuntimeError):
    """Raised when the UCI child process or stdout reader cannot be proven stopped."""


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
        # UCI lifecycle: idle -> starting -> awaiting_info -> searching -> synchronizing -> idle.
        self.search_phase = "idle"
        self.reader_thread = None
        self._session_counter = 0
        self.session = None
        self.active_search_id = None
        self._cancel_deadlines = {}
        self.request_search_ids = {}
        self.cancelled_request_ids = set()
        # Narrow test-only telemetry proves which request was stopped and when
        # its serialized UCI search completed; it is exposed only in test mode.
        self.stop_command_count = 0
        self.last_stop_search_id = None
        self.last_completed_search_id = None
        self.stop_attempt_sequence = 0
        self.stop_attempt_trace = []
        self.last_cancel = None
        # Per-request-thread telemetry preserves the legacy best_move_for_level
        # string return type without allowing concurrent HTTP requests to mix metrics.
        self._search_local = threading.local()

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
            except (subprocess.TimeoutExpired, OSError):
                pass

        if proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass
            try:
                proc.wait(timeout=1.0)
            except (subprocess.TimeoutExpired, OSError):
                pass

        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
            try:
                proc.wait(timeout=1.0)
            except (subprocess.TimeoutExpired, OSError):
                pass

        # Retain every session reference unless poll() proves that the child
        # has exited. _ensure_started() must not create an overlapping process.
        if proc.poll() is None:
            with self.state_lock:
                if self.session is session:
                    session["ready"] = False
            raise ProcessTerminationError(
                "UCI child process is still alive after terminate/kill; "
                "retaining the session and refusing to start a replacement"
            )

        reader = session.get("reader_thread")
        if reader is threading.current_thread():
            with self.state_lock:
                if self.session is session:
                    session["ready"] = False
            raise ProcessTerminationError(
                "UCI stdout reader cannot reap itself; retaining the session"
            )
        if reader is not None:
            reader.join(timeout=1.0)
            if reader.is_alive():
                # Do not close TextIOWrapper.stdout from another thread here:
                # close() can wait on the same I/O lock held by a blocked read.
                # Retain stdout and the reader reference and fail closed instead.
                with self.state_lock:
                    if self.session is session:
                        session["ready"] = False
                raise ProcessTerminationError(
                    "UCI stdout reader did not stop after child exit; "
                    "retaining the session and refusing a replacement"
                )

        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            if pipe is not None:
                try:
                    pipe.close()
                except (OSError, ValueError):
                    pass

        with self.state_lock:
            if self.session is session:
                self.session = None
                self.process = None
                self.output_queue = queue.Queue()
                self.reader_thread = None
            if self.active_search_id == session.get("active_search_id"):
                self.active_search_id = None
                self.busy = False
                self.search_phase = "idle"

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
                "stop_sent_search_id": None,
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

    def _record_stop_attempt_locked(
        self,
        search_id: int,
        *,
        reason: str,
        source: str,
        trigger_request_id=None,
        session=None,
        stop_sent_before_attempt: bool,
        session_ready_before_attempt: bool | None,
        sent: bool,
        outcome: str,
    ) -> None:
        """Record one stop attempt while state_lock is held; bounded to avoid leaks."""
        self.stop_attempt_sequence += 1
        request_client_id = None
        request_id = None
        for (client_id, candidate_request_id), token in self.request_search_ids.items():
            if token == search_id:
                request_client_id = client_id
                request_id = candidate_request_id
                break
        self.stop_attempt_trace.append({
            "sequence": self.stop_attempt_sequence,
            "attemptedAtMonotonicNs": time.monotonic_ns(),
            "searchId": search_id,
            "lastCompletedSearchId": self.last_completed_search_id,
            "searchCompletedBeforeAttempt": self.last_completed_search_id == search_id,
            "alreadyStopSentForSearch": stop_sent_before_attempt,
            "sessionActiveSearchId": session.get("active_search_id") if session is not None else None,
            "sessionStopSentSearchId": session.get("stop_sent_search_id") if session is not None else None,
            "sessionReady": session_ready_before_attempt,
            "clientId": request_client_id,
            "requestId": request_id,
            "triggerRequestId": (
                str(trigger_request_id) if trigger_request_id is not None else None
            ),
            "reason": reason,
            "source": source,
            "searchPhase": self.search_phase,
            "busy": self.busy,
            "activeSearchId": self.active_search_id,
            "generation": self.generation,
            "processId": session.get("process_id") if session is not None else None,
            "sent": sent,
            "outcome": outcome,
        })
        if len(self.stop_attempt_trace) > 128:
            del self.stop_attempt_trace[:-128]

    def _send_stop_if_active(
        self,
        search_id: int,
        *,
        reason: str = "unspecified_invalidation",
        source: str = "_send_stop_if_active",
        trigger_request_id=None,
    ) -> bool:
        # Match the target while holding the same write/state lock order used
        # when a search is installed. A delayed cancellation cannot stop B.
        # A successful stop remains latched to this search identity until its
        # bestmove + readyok handshake completes; replacement/cancel paths may
        # race during that interval but must not write another UCI stop.
        with self.write_lock:
            with self.state_lock:
                session = self.session
                stop_sent_before = bool(
                    session is not None and session.get("stop_sent_search_id") == search_id
                )
                session_ready_before = session.get("ready") if session is not None else None
                if (
                    session is None
                    or not self.busy
                    or self.active_search_id != search_id
                    or session["process"].poll() is not None
                ):
                    self._record_stop_attempt_locked(
                        search_id, reason=reason, source=source,
                        trigger_request_id=trigger_request_id, session=session,
                        stop_sent_before_attempt=stop_sent_before,
                        session_ready_before_attempt=session_ready_before,
                        sent=False, outcome="not_active_or_session_unavailable",
                    )
                    return False
                if session.get("stop_sent_search_id") == search_id:
                    self._record_stop_attempt_locked(
                        search_id, reason=reason, source=source,
                        trigger_request_id=trigger_request_id, session=session,
                        stop_sent_before_attempt=True,
                        session_ready_before_attempt=session_ready_before,
                        sent=False, outcome="suppressed_already_sent_for_search",
                    )
                    return False
                proc = session["process"]
                try:
                    proc.stdin.write("stop\n")
                    proc.stdin.flush()
                except (BrokenPipeError, OSError, ValueError):
                    self._record_stop_attempt_locked(
                        search_id, reason=reason, source=source,
                        trigger_request_id=trigger_request_id, session=session,
                        stop_sent_before_attempt=stop_sent_before,
                        session_ready_before_attempt=session_ready_before,
                        sent=False, outcome="write_failed",
                    )
                    return False
                session["active_search_id"] = search_id
                session["stop_sent_search_id"] = search_id
                self._cancel_deadlines[search_id] = time.monotonic() + self.STOP_TIMEOUT
                self.stop_command_count += 1
                self.last_stop_search_id = search_id
                self._record_stop_attempt_locked(
                    search_id, reason=reason, source=source,
                    trigger_request_id=trigger_request_id, session=session,
                    stop_sent_before_attempt=stop_sent_before,
                    session_ready_before_attempt=session_ready_before,
                    sent=True, outcome="sent_to_uci_stdin",
                )
                return True

    def invalidate(
        self,
        search_id: int | None = None,
        *,
        reason: str = "request_invalidation",
        source: str = "invalidate",
        trigger_request_id=None,
    ) -> int:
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
            self._send_stop_if_active(
                target, reason=reason, source=source,
                trigger_request_id=trigger_request_id,
            )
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
            self._send_stop_if_active(
                target,
                reason="superseded_by_client_request",
                source="_begin_client_request",
                trigger_request_id=request_id,
            )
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
            stop_attempt_sequence_before = self.stop_attempt_sequence
            if search_id is None:
                self.cancelled_request_ids.add(key)
                if len(self.cancelled_request_ids) > 4096:
                    self.cancelled_request_ids.pop()
                self.last_cancel = {
                    "clientId": client_id,
                    "requestId": str(request_id),
                    "searchId": None,
                    "pending": True,
                    "stopSent": False,
                }
                return {"cancelled": True, "stale": False, "pending": True, "generation": generation}
        token = self.invalidate(
            search_id,
            reason="explicit_cancel",
            source="cancel_request",
        )
        with self.state_lock:
            stop_sent = any(
                event["sequence"] > stop_attempt_sequence_before
                and event["searchId"] == search_id
                and event["source"] == "cancel_request"
                and event["sent"] is True
                for event in self.stop_attempt_trace
            )
            self.last_cancel = {
                "clientId": client_id,
                "requestId": str(request_id),
                "searchId": search_id,
                "pending": False,
                "stopSent": stop_sent,
            }
        return {"cancelled": token != generation, "stale": token == generation, "generation": token}

    def _begin_request(self) -> int:
        return self.invalidate(
            reason="superseded_by_legacy_request",
            source="_begin_request",
        )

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
        history: list[str] | None = None,
        start_fen: str | None = None,
    ):
        if history is None:
            position_command = "position fen " + fen
        else:
            position_command = build_uci_position_command(
                start_fen or START_FEN,
                history,
                expected_fen=fen,
            )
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
            search_started_at = None
            bestmove_received_at = None
            bridge_timeout_requested = False
            try:
                with self.write_lock:
                    with self.state_lock:
                        if expected_token != self.generation:
                            return expected_token, {}, "0000"
                        if self.session is not session or session["process"].poll() is not None:
                            raise RuntimeError("UCI process session changed before search start")
                        self.busy = True
                        self.search_phase = "starting"
                        self.active_search_id = expected_token
                        session["active_search_id"] = expected_token
                        session["stop_sent_search_id"] = None
                        started = True
                    proc = session["process"]
                    proc.stdin.write(f"setoption name MultiPV value {effective_mpv}\n")
                    proc.stdin.write(position_command + "\n")
                    search_started_at = time.monotonic()
                    proc.stdin.write(go + "\n")
                    proc.stdin.flush()
                    # The go command was flushed; wait for actual UCI output before
                    # reporting that the engine has entered its search phase.
                    with self.state_lock:
                        if self.session is session and self.active_search_id == expected_token:
                            self.search_phase = "awaiting_info"

                # Keep each depth's MultiPV lines together. Never combine an
                # updated line from depth d with another line from depth d-1.
                by_depth = {}
                last_completed_best = {}
                best_completed_depth = -1
                bestmove = None
                root_tablebase = False
                search_deadline = search_started_at + self.SEARCH_TIMEOUT
                while bestmove is None:
                    now = time.monotonic()
                    with self.state_lock:
                        cancelled = expected_token != self.generation
                        stop_deadline = self._cancel_deadlines.get(expected_token)
                    deadline = stop_deadline if stop_deadline is not None else search_deadline
                    remaining = deadline - now
                    if remaining <= 0:
                        if stop_deadline is None and now >= search_deadline:
                            bridge_timeout_requested = True
                        if stop_deadline is not None and now >= stop_deadline:
                            self._shutdown_session(session)
                            if cancelled:
                                return expected_token, {}, "0000"
                            raise TimeoutError("UCI engine did not return bestmove after stop")
                        if self._send_stop_if_active(
                            expected_token,
                            reason="bridge_search_timeout",
                            source="_run_search.deadline",
                        ):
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
                        with self.state_lock:
                            if self.active_search_id == expected_token and self.search_phase == "awaiting_info":
                                self.search_phase = "searching"
                    if line == "info string pychess-root-tablebase":
                        root_tablebase = True
                    elif line.startswith("info "):
                        parsed = parse_info_line(line)
                        if parsed is not None and (
                            parsed["depth"] > 0
                            or (
                                parsed["depth"] == 0
                                and effective_mpv == 1
                                and parsed["multipv"] == 1
                                and bool(parsed["pv"])
                            )
                        ) and 1 <= parsed["multipv"] <= effective_mpv:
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
                        bestmove_received_at = time.monotonic()
                        with self.state_lock:
                            if self.active_search_id == expected_token:
                                self.search_phase = "synchronizing"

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
                elapsed_ms = max(
                    0,
                    round(((bestmove_received_at or time.monotonic()) - search_started_at) * 1000),
                )
                if bridge_timeout_requested:
                    stop_reason = "bridge_timeout_stop"
                elif best_completed_depth >= depth:
                    stop_reason = "depth_reached"
                elif best_completed_depth == 0:
                    stop_reason = "depth_zero_result"
                elif best_completed_depth > 0:
                    stop_reason = "stopped_before_requested_depth"
                else:
                    stop_reason = "no_completed_iteration"

                selected = dict(last_completed_best)
                root_info = selected.get(1)
                if root_info is not None:
                    root_info = dict(root_info)
                    root_info["elapsedMs"] = elapsed_ms
                    root_info["stopReason"] = stop_reason
                    if root_tablebase and type(root_info.get("depth")) is int and root_info["depth"] == 0:
                        root_info["source"] = "syzygy_root"
                    selected[1] = root_info
                telemetry = {
                    "nodes": root_info.get("nodes") if root_info is not None else None,
                    "nps": root_info.get("nps") if root_info is not None else None,
                    "elapsedMs": elapsed_ms,
                    "stopReason": stop_reason,
                }
                return expected_token, SearchInfoMap(selected, telemetry=telemetry), bestmove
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
                        # This marker is committed before search_lock is released,
                        # so a subsequent go cannot be reported ahead of this end.
                        self.last_completed_search_id = expected_token
                        if self.active_search_id == expected_token:
                            self.active_search_id = None
                            self.busy = False
                            self.search_phase = "idle"
                        session["active_search_id"] = None
                        if session.get("stop_sent_search_id") == expected_token:
                            session["stop_sent_search_id"] = None
                        self._cancel_deadlines.pop(expected_token, None)

    def test_diagnostics(self):
        """Return narrowly scoped UCI lifecycle facts for deterministic CI tests."""
        with self.state_lock:
            return {
                "activeSearchId": self.active_search_id,
                "lastCompletedSearchId": self.last_completed_search_id,
                "stopCommandCount": self.stop_command_count,
                "lastStopSearchId": self.last_stop_search_id,
                "lastCancel": dict(self.last_cancel) if self.last_cancel else None,
                "stopTrace": [dict(event) for event in self.stop_attempt_trace],
            }

    def analyze_moves(
        self, fen: str, moves: list[tuple], depth: int,
        client_id=None, request_id=None, history=None, start_fen=None,
    ) -> dict:
        token, request_key, cancelled = self._begin_client_request(client_id, request_id)
        if cancelled:
            return {"stale": True, "generation": self.generation}
        uci_moves = [move_to_uci(move) for move in moves]
        try:
            search_token, infos, bestmove = self._run_search(
                fen, depth, uci_moves, len(uci_moves), token,
                history=history, start_fen=start_fen,
            )
        finally:
            if request_key is not None:
                with self.state_lock:
                    if self.request_search_ids.get(request_key) == token:
                        self.request_search_ids.pop(request_key, None)
        if search_token != token or not self.token_is_current(token):
            return {"stale": True, "generation": token}
        ambiguous_mate_zero = any(
            isinstance(info.get("score"), dict)
            and info["score"].get("kind") == "mate"
            and info["score"].get("value") == 0
            for info in infos.values()
        )
        allowed = set(uci_moves)
        candidates = []
        pos, _normalized_history = _game_position(
            fen, history, start_fen or START_FEN
        )
        seen = set()
        for multipv in sorted(infos):
            info = infos[multipv]
            raw_pv = info.get("pv")
            if not isinstance(raw_pv, list) or not raw_pv:
                continue
            validated_pv = _validated_pv(pos, raw_pv)
            if len(validated_pv) != len(raw_pv):
                # A partial legal prefix is not a complete engine line. Do not
                # classify a candidate whose PV contains an illegal or
                # post-terminal continuation.
                continue
            first = validated_pv[0]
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
                "pv": validated_pv,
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
        complete = complete and not ambiguous_mate_zero
        candidates = classify_candidates(candidates) if complete else []
        selected_best = bestmove if bestmove in allowed else (candidates[0]["uci"] if candidates else None)
        telemetry = getattr(infos, "telemetry", {})
        return {
            "stale": False,
            "generation": token,
            "fen": fen,
            "depth": max((item["depth"] for item in infos.values()), default=0),
            "complete": complete,
            "bestmove": selected_best,
            "legalMoveCount": len(moves),
            "moves": candidates,
            "nodes": telemetry.get("nodes"),
            "nps": telemetry.get("nps"),
            "elapsedMs": telemetry.get("elapsedMs"),
            "stopReason": telemetry.get("stopReason"),
            "warning": (
                "أعاد المحرك نتيجة mate=0 ملتبسة لأحد البدائل؛ أُخفيت مقارنة النقلات منعًا لتفسير غير موثوق."
                if ambiguous_mate_zero else
                None if complete else
                "لم تكتمل مجموعة MultiPV عند عمق واحد؛ النتائج المعروضة جزئية ولا تمثل تصنيفًا نهائيًا."
            ),
        }

    def best_move(
        self, fen: str, depth: int = 4, client_id=None, request_id=None,
        history=None, start_fen=None, moves=None,
    ) -> str | None:
        if history is not None and moves is not None and history != moves:
            raise ValueError("history and moves aliases must contain the same move list")
        if history is None:
            history = moves
        token, request_key, cancelled = self._begin_client_request(client_id, request_id)
        if cancelled:
            raise StaleRequestError("Request was cancelled before it started")
        try:
            search_token, _infos, bestmove = self._run_search(
                fen, depth, None, 1, token,
                history=history, start_fen=start_fen,
            )
        finally:
            if request_key is not None:
                with self.state_lock:
                    if self.request_search_ids.get(request_key) == token:
                        self.request_search_ids.pop(request_key, None)
        if search_token != token or not self.token_is_current(token):
            raise StaleRequestError("Search was superseded")
        return None if bestmove in ("0000", "(none)") else bestmove

    def best_move_analysis(
        self, fen: str, depth: int = 4, client_id=None, request_id=None,
        history=None, start_fen=None, moves=None, multipv: int = 1,
    ) -> dict:
        """Return a root move and complete same-depth MultiPV lines when requested."""
        if history is not None and moves is not None and history != moves:
            raise ValueError("history and moves aliases must contain the same move list")
        if history is None:
            history = moves
        if isinstance(multipv, bool) or not isinstance(multipv, int) or not 1 <= multipv <= MAX_BEST_MOVE_COMPARISON_LINES:
            raise ValueError(
                f"multipv must be an integer between 1 and {MAX_BEST_MOVE_COMPARISON_LINES}"
            )
        token, request_key, cancelled = self._begin_client_request(client_id, request_id)
        if cancelled:
            raise StaleRequestError("Request was cancelled before it started")
        try:
            search_token, infos, bestmove = self._run_search(
                fen, depth, None, multipv, token,
                history=history, start_fen=start_fen,
            )
        finally:
            if request_key is not None:
                with self.state_lock:
                    if self.request_search_ids.get(request_key) == token:
                        self.request_search_ids.pop(request_key, None)
        if search_token != token or not self.token_is_current(token):
            raise StaleRequestError("Search was superseded")
        telemetry = getattr(infos, "telemetry", {})
        return {
            "bestmove": None if bestmove in ("0000", "(none)") else bestmove,
            "info": infos.get(1),
            "infos": infos,
            "multipv": multipv,
            "generation": token,
            "nodes": telemetry.get("nodes"),
            "nps": telemetry.get("nps"),
            "elapsedMs": telemetry.get("elapsedMs"),
            "stopReason": telemetry.get("stopReason"),
        }


    def best_move_analysis_for_level(
        self, fen: str, level: int = DEFAULT_OPPONENT_LEVEL,
        client_id=None, request_id=None, history=None, start_fen=None,
    ) -> dict:
        """Run a level-bounded MultiPV search with the complete game history."""
        profile = OPPONENT_PROFILES.get(level) if type(level) is int else None
        if profile is None:
            raise ValueError("opponent level must be an integer from 1 to 5")
        position = Position(fen, strict_fen=True)
        legal_uci = [move_to_uci(move) for move in position.legal_moves()]
        if not legal_uci:
            return {
                "move": None,
                "bestmove": None,
                "info": None,
                "level": level,
                "depth": profile["depth"],
                "multipv_complete": False,
                "nodes": None,
                "nps": None,
                "elapsedMs": 0,
                "stopReason": "not_searched",
            }
        requested = min(profile["multipv"], len(legal_uci))
        token, request_key, cancelled = self._begin_client_request(client_id, request_id)
        if cancelled:
            raise StaleRequestError("Request was cancelled before it started")
        try:
            search_token, infos, bestmove = self._run_search(
                fen, profile["depth"], None, requested, token,
                history=history, start_fen=start_fen,
            )
        finally:
            if request_key is not None:
                with self.state_lock:
                    if self.request_search_ids.get(request_key) == token:
                        self.request_search_ids.pop(request_key, None)
        if search_token != token or not self.token_is_current(token):
            raise StaleRequestError("Search was superseded")
        policy_move = select_opponent_move(
            position, infos, level, history=history, expected_multipv=requested,
            expected_depth=profile["depth"], bestmove=bestmove,
        )
        complete = policy_move in legal_uci
        chosen = policy_move if complete else (bestmove if bestmove in legal_uci else None)
        root_info = _verified_opponent_root_info(
            position, infos.get(1) if isinstance(infos, dict) else None,
            bestmove, profile["depth"],
        )
        telemetry = getattr(infos, "telemetry", {})
        return {
            "move": chosen,
            "bestmove": bestmove if bestmove in legal_uci else None,
            "info": root_info,
            "level": level,
            "depth": profile["depth"],
            "multipv_complete": complete,
            "nodes": telemetry.get("nodes"),
            "nps": telemetry.get("nps"),
            "elapsedMs": telemetry.get("elapsedMs"),
            "stopReason": telemetry.get("stopReason"),
        }

    def clear_last_search_telemetry(self):
        """Clear telemetry for the current request thread before a legacy search call."""
        self._search_local.telemetry = {
            "nodes": None, "nps": None, "elapsedMs": 0, "stopReason": "not_searched",
        }

    def last_search_telemetry(self) -> dict:
        """Return telemetry from the last best_move_for_level call in this thread."""
        return dict(getattr(self._search_local, "telemetry", {
            "nodes": None, "nps": None, "elapsedMs": 0, "stopReason": "not_searched",
        }))

    def best_move_for_level(
        self, fen: str, level: int = DEFAULT_OPPONENT_LEVEL,
        client_id=None, request_id=None, history=None, start_fen=None,
    ) -> str | None:
        analysis = self.best_move_analysis_for_level(
            fen, level=level, client_id=client_id, request_id=request_id,
            history=history, start_fen=start_fen,
        )
        self._search_local.telemetry = {
            key: analysis.get(key)
            for key in ("nodes", "nps", "elapsedMs", "stopReason")
        }
        return analysis.get("move")

    def close(self):
        # Invalidate first; if a search owns the protocol, it alone consumes
        # bestmove/readyok. Waiting for search_lock prevents a second reader.
        self.invalidate(reason="engine_shutdown", source="close")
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


_test_engine_path = (
    os.environ.get("PYCHESS_TEST_ENGINE_PATH")
    if os.environ.get("PYCHESS_TEST_DIAGNOSTICS") == "1"
    else None
)
ENGINE = EngineBridge(Path(_test_engine_path) if _test_engine_path else None)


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



def parse_opponent_level(payload: dict, default: int = DEFAULT_OPPONENT_LEVEL) -> int:
    raw = payload.get("opponentLevel", default)
    if isinstance(raw, bool):
        raise ValueError("opponentLevel must be an integer from 1 to 5")
    if isinstance(raw, int):
        level = raw
    elif isinstance(raw, str) and re.fullmatch(r"[0-9]+", raw.strip()):
        level = int(raw.strip())
    else:
        raise ValueError("opponentLevel must be an integer from 1 to 5")
    if level not in OPPONENT_PROFILES:
        raise ValueError("opponentLevel must be between 1 and 5")
    return level


def _valid_opponent_score(score: dict) -> bool:
    if (
        not isinstance(score, dict)
        or score.get("kind") not in ("cp", "mate")
        or type(score.get("value")) is not int
        or (score.get("kind") == "mate" and score.get("value") == 0)
    ):
        return False
    try:
        score_order_key(score)
    except (TypeError, ValueError):
        return False
    return True


def _within_opponent_skill_window(best_score: dict, candidate_score: dict,
                                  profile: dict) -> bool:
    if not _valid_opponent_score(best_score) or not _valid_opponent_score(candidate_score):
        return False
    if score_order_key(candidate_score) > score_order_key(best_score):
        return False
    best_kind, candidate_kind = best_score["kind"], candidate_score["kind"]
    best_value, candidate_value = best_score["value"], candidate_score["value"]
    if best_kind == candidate_kind == "cp":
        return best_value - candidate_value <= profile["max_loss_cp"]
    if best_kind == candidate_kind == "mate":
        if best_value > 0 and candidate_value > 0:
            return candidate_value - best_value <= profile["mate_slack"]
        if best_value < 0 and candidate_value < 0:
            return abs(best_value) - abs(candidate_value) <= profile["mate_slack"]
    return False


def _verified_opponent_root_info(position: Position, info: dict | None,
                                 bestmove: str | None, expected_depth: int) -> dict | None:
    if not isinstance(info, dict):
        return None
    pv = info.get("pv")
    if (
        type(info.get("depth")) is not int or info["depth"] != expected_depth
        or type(info.get("multipv", 1)) is not int or info.get("multipv", 1) != 1
        or not _valid_opponent_score(info.get("score"))
        or not isinstance(pv, list) or not pv or pv[0] != bestmove
    ):
        return None
    checked = _validated_pv(position, pv)
    if len(checked) != len(pv) or checked[0] != bestmove:
        return None
    return dict(info)


def select_opponent_move(
    position: Position, infos: dict, level: int,
    history: list[str] | None = None,
    expected_multipv: int | None = None,
    expected_depth: int | None = None,
    bestmove: str | None = None,
) -> str | None:
    """Choose only from complete same-depth MultiPV lines with legal full PVs."""
    profile = OPPONENT_PROFILES.get(level) if type(level) is int else None
    if profile is None or not isinstance(infos, dict) or not infos:
        return None
    expected_multipv = profile["multipv"] if expected_multipv is None else expected_multipv
    expected_depth = profile["depth"] if expected_depth is None else expected_depth
    if (
        type(expected_multipv) is not int or expected_multipv < 1
        or type(expected_depth) is not int or expected_depth < 1
        or set(infos) != set(range(1, expected_multipv + 1))
    ):
        return None
    legal = {move_to_uci(move) for move in position.legal_moves()}
    candidates, seen, previous_key = [], set(), None
    for rank in range(1, expected_multipv + 1):
        info = infos.get(rank)
        if not isinstance(info, dict):
            return None
        pv, score = info.get("pv"), info.get("score")
        if (
            type(info.get("depth")) is not int or info["depth"] != expected_depth
            or type(info.get("multipv", rank)) is not int or info.get("multipv", rank) != rank
            or not _valid_opponent_score(score)
            or not isinstance(pv, list) or not pv
            or not isinstance(pv[0], str) or pv[0] not in legal or pv[0] in seen
        ):
            return None
        checked = _validated_pv(position, pv)
        if len(checked) != len(pv):
            return None
        key = score_order_key(score)
        if previous_key is not None and key > previous_key:
            return None
        previous_key = key
        seen.add(pv[0])
        candidates.append({"move": pv[0], "score": score, "rank": rank})
    if not candidates or candidates[0]["move"] != bestmove:
        return None
    best_score = candidates[0]["score"]
    eligible = [item for item in candidates
                if _within_opponent_skill_window(best_score, item["score"], profile)]
    if not eligible:
        return candidates[0]["move"]
    if len(eligible) == 1:
        return eligible[0]["move"]
    seed = (position.to_fen() + "\n"
            + (" ".join(history) if history is not None else "-")
            + "\n" + str(level)).encode("utf-8")
    slot = int.from_bytes(hashlib.sha256(seed).digest()[:8], "big")
    weights = [item["rank"] ** 2 for item in eligible]
    slot %= sum(weights)
    for item, weight in zip(eligible, weights):
        if slot < weight:
            return item["move"]
        slot -= weight
    return candidates[0]["move"]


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


def annotate_depth_completion(result: dict, requested_depth: int) -> dict:
    """Keep stale/cancelled requests separate from completed search results."""
    if result.get("stale") is True:
        # A cancelled or superseded search did not produce a user-facing depth
        # result. Do not misreport its absent depth as depth 0.
        return result
    actual_depth = result.get("depth")
    depth_reached = type(actual_depth) is int and actual_depth == requested_depth
    result["requestedDepth"] = requested_depth
    result["depthReached"] = depth_reached
    if not depth_reached:
        completed = actual_depth if type(actual_depth) is int and actual_depth >= 0 else 0
        depth_warning = (
            f"لم يصل البحث إلى العمق المطلوب {requested_depth}؛ "
            f"آخر عمق مكتمل هو {completed}."
        )
        existing_warning = result.get("warning")
        result["warning"] = (
            f"{existing_warning} {depth_warning}" if existing_warning else depth_warning
        )
    return result

def analyze_payload(payload: dict) -> dict:
    fen = payload.get("fen", START_FEN)
    square = payload.get("from", "")
    if not isinstance(fen, str) or not isinstance(square, str):
        raise ValueError("fen and from must be strings")
    depth = parse_request_depth(payload, DEFAULT_DEPTH)
    client_id, request_id = request_identity(payload)
    start_fen = _request_start_fen(payload)
    pos, history = _game_position(fen, _payload_history(payload), start_fen)
    terminal = pos.automatic_draw_status()
    if terminal is not None:
        terminal_text = {
            "checkmate": "كش مات: انتهت المباراة ولا توجد نقلة قانونية.",
            "stalemate": "جمود: انتهت المباراة ولا توجد نقلة قانونية.",
            "dead_position": "تعادل تلقائي: الوضعية ميتة بحسب كاشف المحرك.",
            "fivefold_repetition": "تعادل تلقائي: انتهت المباراة بسبب التكرار الخماسي.",
            "seventyfive_moves": "تعادل تلقائي: انتهت المباراة بقاعدة الخمس والسبعين نقلة.",
        }.get(terminal, "انتهت المباراة؛ لا يمكن تحليل نقلات إضافية.")
        return {
            "stale": False,
            "fen": pos.to_fen(),
            "startFen": start_fen,
            "from": square,
            "terminal": terminal,
            "terminalText": terminal_text,
            "requestedDepth": depth,
            "depthReached": False,
            "depth": 0,
            "complete": True,
            "legalMoveCount": 0,
            "moves": [],
            "nodes": None,
            "nps": None,
            "elapsedMs": 0,
            "stopReason": "not_searched",
            "warning": terminal_text,
        }
    origin = square_index(square)
    piece = pos.board[origin]
    if piece == ".":
        raise ValueError("No piece on selected square")
    if piece.isupper() != (pos.turn == "w"):
        raise ValueError("Select a piece belonging to the side to move")
    moves = [move for move in pos.legal_moves() if move[0] == origin]
    if not moves:
        return {
            "stale": False, "fen": fen, "startFen": start_fen, "from": square,
            "requestedDepth": depth, "depthReached": False, "depth": 0,
            "complete": True, "legalMoveCount": 0, "moves": [],
            "nodes": None, "nps": None, "elapsedMs": 0, "stopReason": "not_searched",
            "warning": None,
        }
    result = ENGINE.analyze_moves(
        fen, moves, depth, client_id=client_id, request_id=request_id,
        history=history, start_fen=start_fen,
    )
    result["startFen"] = start_fen
    result["from"] = square
    return annotate_depth_completion(result, depth)


class GameFinishedError(Exception):
    def __init__(self, status):
        super().__init__(f"Game is already finished: {status}")
        self.status = status


class DrawClaimError(ValueError):
    """A legal-request validation error that maps to HTTP 409 for claim APIs."""
    pass


class GameSessionError(Exception):
    """A client game context that is absent, stale, or conflicts with server state."""
    pass


_GAME_SESSION_LOCK = threading.RLock()
_GAME_SESSIONS = {}


def _payload_history(payload: dict):
    """Read the current history field or the legacy UCI-move-list alias."""
    if "history" in payload and "moves" in payload:
        if payload["history"] != payload["moves"]:
            raise ValueError("history and moves aliases must contain the same move list")
        return payload["history"]
    return payload.get("history", payload.get("moves"))


def replay_game_history(moves, start_fen: str = START_FEN):
    """Compatibility API: replay a complete UCI history from its declared origin."""
    if moves is None:
        raise ValueError("A complete game history is required")
    if not isinstance(moves, list) or len(moves) > MAX_GAME_HISTORY_PLY:
        raise ValueError(f"Game history is too long or invalid (maximum {MAX_GAME_HISTORY_PLY} plies)")
    position = Position(start_fen, strict_fen=True)
    normalized = []
    for index, token in enumerate(moves):
        if not isinstance(token, str):
            raise ValueError(f"Invalid UCI move at history index {index}")
        if position.automatic_draw_status() is not None:
            raise ValueError("Game history contains moves after the game already ended")
        move = uci_to_move(position, token)
        if move is None:
            raise ValueError(f"Illegal UCI move at history index {index}: {token}")
        canonical = move_to_uci(move)
        position.make_move(move)
        normalized.append(canonical)
    return position, normalized


def automatic_game_status(position: Position):
    """Compatibility wrapper for checkmate/stalemate and automatic draw results."""
    return position.automatic_draw_status()


def draw_claim_options(position: Position) -> dict:
    """Expose the legacy claimable/claimMoves shape without weakening rule checks."""
    claimable = {"threefold": False, "fiftyMove": False}
    claim_moves = {"threefold": [], "fiftyMove": []}
    if automatic_game_status(position) is not None:
        return {"claimable": claimable, "claimMoves": claim_moves}
    for option in position.draw_claim_options():
        if option["claim"] == "threefold_repetition":
            key = "threefold"
        elif option["claim"] == "fifty_moves":
            key = "fiftyMove"
        else:
            continue
        if option["move"] is None:
            claimable[key] = True
        else:
            claim_moves[key].append(option["move"])
    return {"claimable": claimable, "claimMoves": claim_moves}


def _request_start_fen(payload: dict) -> str:
    start_fen = payload.get("startFen", START_FEN)
    if not isinstance(start_fen, str) or not start_fen or len(start_fen) > 160:
        raise ValueError("startFen must be a non-empty FEN string of at most 160 characters")
    # A start FEN is authoritative only when a complete move list is supplied.
    # FEN-only study requests remain compatible and use their current FEN directly.
    return start_fen


def _game_position(fen: str, history, start_fen: str = START_FEN):
    """Rebuild a game from its declared origin and full UCI history."""
    if not isinstance(start_fen, str) or not start_fen or len(start_fen) > 160:
        raise ValueError("startFen must be a non-empty FEN string of at most 160 characters")
    if history is None:
        return Position(fen, strict_fen=True), None
    pos, copied = replay_game_history(history, start_fen=start_fen)
    if pos.to_fen() != fen:
        raise ValueError("FEN does not match the supplied game move history")
    return pos, copied


def _game_status(pos):
    automatic = automatic_game_status(pos)
    return {
        "status": automatic,
        "claimOptions": pos.draw_claim_options() if automatic is None else [],
    }


def _saved_draw_claim_details(
    pos: Position,
    claim_record,
    announced_move=None,
    *,
    engine_claim: bool = False,
):
    """Normalize and revalidate a persisted draw claim without changing position."""
    if claim_record is None:
        if announced_move is not None:
            raise ValueError("announcedMove requires a saved draw claim")
        return None, None

    if isinstance(claim_record, str):
        kind = claim_record
        move = announced_move
    elif isinstance(claim_record, dict):
        kind = claim_record.get("kind", claim_record.get("claim"))
        recorded_move = claim_record.get(
            "intendedMove", claim_record.get("move")
        )
        if (
            announced_move is not None
            and recorded_move is not None
            and announced_move != recorded_move
        ):
            raise ValueError("Saved draw claim has conflicting announced moves")
        move = announced_move if announced_move is not None else recorded_move
    else:
        raise ValueError("Saved draw claim is invalid")

    if not isinstance(kind, str):
        raise ValueError("Saved draw claim is invalid")
    normalized = {
        "threefold": "threefold_repetition",
        "threefold_repetition": "threefold_repetition",
        "fiftyMove": "fifty_moves",
        "fifty_moves": "fifty_moves",
    }.get(kind)
    if normalized is None or (move is not None and not isinstance(move, str)):
        raise ValueError("Saved draw claim is invalid")

    if engine_claim:
        if pos.turn != "b":
            raise ValueError("An engine draw claim can only be restored on the engine's turn")
    elif pos.turn != "w":
        raise ValueError("A human draw claim can only be restored on White's turn")

    if move is not None:
        parsed_move = uci_to_move(pos, move)
        if parsed_move is None:
            raise ValueError("Invalid saved draw claim move")
        move = move_to_uci(parsed_move)

    if automatic_game_status(pos) is not None:
        raise ValueError("Saved draw claim is invalid in an automatically finished game")
    available = any(
        option["claim"] == normalized and option["move"] == move
        for option in pos.draw_claim_options()
    )
    if not available:
        raise ValueError("Saved claimed draw is no longer available in this position")
    return normalized, move


def _game_context_enabled(payload: dict) -> bool:
    value = payload.get("gameContext", False)
    if type(value) is not bool:
        raise ValueError("gameContext must be a boolean")
    if not value and (payload.get("gameStatus") is not None or payload.get("gameClaim") is not None):
        raise ValueError("gameStatus and gameClaim require a verified game context")
    return value


def _game_session_client_id(payload: dict) -> str:
    client_id = payload.get("clientId")
    if not isinstance(client_id, str) or not client_id or len(client_id) > 128:
        raise GameSessionError("معرّف جلسة المباراة غير صالح؛ أعد التحقق من حالة المباراة.")
    return client_id


def _game_session_fingerprint(fen: str, start_fen: str, history: list[str]) -> str:
    record = json.dumps(
        [start_fen, history, fen],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(record).hexdigest()


def _resolve_game_outcome(pos: Position, status_hint=None, claim_record=None):
    """Derive a terminal result from rules and revalidate any accepted draw claim."""
    automatic = automatic_game_status(pos)
    if automatic is not None:
        if claim_record is not None:
            raise ValueError("An automatically finished game cannot also contain a draw claim")
        if status_hint not in (None, automatic):
            raise ValueError("Saved game status does not match the authoritative position")
        return automatic, None

    if claim_record is None:
        if status_hint is not None:
            raise ValueError("A claimed draw status requires a verifiable saved claim record")
        return None, None

    human_statuses = {
        "threefold_repetition": "threefold_repetition",
        "threefold_claim": "threefold_repetition",
        "fifty_moves": "fifty_moves",
        "fifty_moves_claim": "fifty_moves",
    }
    if status_hint == "draw_claimed_by_engine":
        engine_claim = True
    elif status_hint is None:
        engine_claim = pos.turn == "b"
    elif status_hint in human_statuses:
        engine_claim = False
    else:
        raise ValueError("Saved game status is not a supported draw-claim result")

    normalized, move = _saved_draw_claim_details(
        pos, claim_record, engine_claim=engine_claim
    )
    result_status = (
        "draw_claimed_by_engine"
        if engine_claim
        else ("threefold_repetition" if normalized == "threefold_repetition" else "fifty_moves")
    )
    if status_hint is not None:
        normalized_hint = (
            "draw_claimed_by_engine"
            if status_hint == "draw_claimed_by_engine"
            else human_statuses.get(status_hint)
        )
        if normalized_hint != result_status:
            raise ValueError("Saved draw claim actor or type does not match the position")
    return result_status, {"claim": normalized, "move": move}


def _lookup_game_session(client_id: str):
    with _GAME_SESSION_LOCK:
        entry = _GAME_SESSIONS.get(client_id)
        if entry is None:
            return None
        return {
            "fingerprint": entry["fingerprint"],
            "status": entry["status"],
            "claim": dict(entry["claim"]) if isinstance(entry.get("claim"), dict) else None,
            "revision": entry.get("revision", 1),
        }


def _remember_game_session(
    payload: dict,
    fen: str,
    start_fen: str,
    history,
    status=None,
    claim_record=None,
    *,
    force_new_revision: bool = False,
):
    if not _game_context_enabled(payload):
        return None
    client_id = _game_session_client_id(payload)
    if not isinstance(history, list):
        raise GameSessionError("لا يمكن توثيق مباراة دون سجل نقلات كامل.")
    pos, normalized_history = _game_position(fen, history, start_fen)
    resolved_status, normalized_claim = _resolve_game_outcome(
        pos, status_hint=status, claim_record=claim_record
    )
    fingerprint = _game_session_fingerprint(
        pos.to_fen(), start_fen, normalized_history
    )
    with _GAME_SESSION_LOCK:
        previous = _GAME_SESSIONS.get(client_id)
        previous_revision = previous.get("revision", 1) if previous is not None else 0
        unchanged = (
            previous is not None
            and previous.get("fingerprint") == fingerprint
            and previous.get("status") == resolved_status
            and previous.get("claim") == normalized_claim
        )
        if unchanged and not force_new_revision:
            revision = previous_revision
        else:
            revision = previous_revision + 1 if previous is not None else 1
        entry = {
            "fingerprint": fingerprint,
            "status": resolved_status,
            "claim": normalized_claim,
            "revision": revision,
        }
        _GAME_SESSIONS.pop(client_id, None)
        _GAME_SESSIONS[client_id] = entry
        while len(_GAME_SESSIONS) > MAX_GAME_SESSIONS:
            oldest = next(iter(_GAME_SESSIONS))
            _GAME_SESSIONS.pop(oldest, None)
    return entry


def _require_game_session(
    payload: dict,
    fen: str,
    start_fen: str,
    history,
    *,
    allow_terminal: bool = False,
):
    if not _game_context_enabled(payload):
        return None
    client_id = _game_session_client_id(payload)
    if not isinstance(history, list):
        raise GameSessionError("سجل المباراة غير مكتمل؛ أعد التحقق من حالة المباراة.")
    fingerprint = _game_session_fingerprint(fen, start_fen, history)
    entry = _lookup_game_session(client_id)
    if entry is None:
        raise GameSessionError("لم تُسجّل حالة هذه المباراة بعد؛ أعد التحقق من وضع اللعب.")
    if entry["fingerprint"] != fingerprint:
        raise GameSessionError("الوضعية أو سجل النقلات تغيّر؛ أعد التحقق قبل متابعة الطلب.")
    if entry["status"] is not None and not allow_terminal:
        raise GameFinishedError(entry["status"])

    if "gameStatus" in payload or "gameClaim" in payload:
        # Draw-claim validity can depend on the complete repetition history.
        # Rebuild from the same validated origin/history used by the session
        # fingerprint; a FEN-only Position would lose threefold context.
        pos, _ = _game_position(fen, history, start_fen)
        claimed_status, claimed_record = _resolve_game_outcome(
            pos,
            status_hint=payload.get("gameStatus"),
            claim_record=payload.get("gameClaim"),
        )
        if claimed_status != entry["status"] or claimed_record != entry["claim"]:
            raise GameSessionError("حالة المباراة المرسلة لا تطابق الحالة التي تحقق منها الخادم.")
    return entry


def _record_game_session_response(payload: dict, result: dict):
    if not _game_context_enabled(payload):
        return
    if "gameStatus" not in payload or "gameClaim" not in payload:
        raise GameSessionError(
            "تحديث حالة الجلسة يحتاج لقطة الحالة التي تحقّق منها العميل."
        )

    expected_session_revision = result.pop("_expectedSessionRevision", None)
    if expected_session_revision is not None and (
        type(expected_session_revision) is not int or expected_session_revision < 1
    ):
        raise GameSessionError("رقم مراجعة جلسة المباراة غير صالح.")

    status = result.get("status")
    claim_record = result.get("drawClaimedByEngine")
    if claim_record is None and status in (
        "threefold_repetition", "fifty_moves", "threefold_claim", "fifty_moves_claim"
    ):
        raw_claim = result.get("claim")
        if isinstance(raw_claim, dict):
            claim_record = raw_claim
        elif isinstance(raw_claim, str):
            claim_record = {
                "claim": raw_claim,
                "move": result.get("announcedMove"),
            }

    # A long engine response may race with a draw claim, undo, or new-game
    # request from another tab using the same clientId. Compare the exact
    # pre-request state and commit while holding the same re-entrant lock.
    # Otherwise an older response could overwrite a newer terminal state.
    input_fen = payload.get("fen", START_FEN)
    input_start_fen = _request_start_fen(payload)
    input_history = _payload_history(payload)
    with _GAME_SESSION_LOCK:
        current_session = _require_game_session(
            payload,
            input_fen,
            input_start_fen,
            input_history,
            allow_terminal=True,
        )
        if (
            expected_session_revision is not None
            and current_session["revision"] != expected_session_revision
        ):
            raise GameSessionError(
                "أُعيد إنشاء جلسة المباراة بعد بدء الطلب؛ تم تجاهل الرد المتقادم."
            )
        _remember_game_session(
            payload,
            result.get("fen"),
            result.get("startFen", input_start_fen),
            result.get("history", result.get("moves")),
            status,
            claim_record,
        )

def game_state_payload(payload: dict) -> dict:
    """Compatibility endpoint shape used by clients predating /api/status."""
    fen = payload.get("fen", START_FEN)
    if not isinstance(fen, str):
        raise ValueError("fen must be a string")
    start_fen = _request_start_fen(payload)
    history = _payload_history(payload)
    pos, normalized = _game_position(fen, history, start_fen)
    status = automatic_game_status(pos)
    engine_claim_status = payload.get("status") == "draw_claimed_by_engine"
    claim = (
        payload.get("drawClaimedByEngine", payload.get("claim"))
        if engine_claim_status else payload.get("claim")
    )
    announced_move = payload.get("announcedMove")
    if engine_claim_status and announced_move is not None:
        raise ValueError("Engine draw claims must keep their announced move in the claim record")
    claimed_statuses = {
        "threefold_claim", "fifty_moves_claim",
        "threefold_repetition", "fifty_moves",
        "draw_claimed_by_engine",
    }
    if engine_claim_status and claim is None:
        raise ValueError("A saved engine draw claim record is required")
    if claim is None and payload.get("status") in claimed_statuses:
        raise ValueError("A saved draw claim record is required")
    if claim is None and announced_move is not None:
        raise ValueError("announcedMove requires a saved draw claim")

    validated_claim = None
    restored_announced_move = None
    if claim is not None:
        translated, restored_announced_move = _saved_draw_claim_details(
            pos,
            claim,
            announced_move,
            engine_claim=engine_claim_status,
        )
        if status is not None:
            raise ValueError("Saved claimed draw is invalid in an automatically finished game")
        validated_claim = {"claim": translated, "move": restored_announced_move}
        status = (
            "draw_claimed_by_engine" if engine_claim_status else
            ("threefold_claim" if translated == "threefold_repetition" else "fifty_moves_claim")
        )

    legacy_claims = draw_claim_options(pos) if status is None else {
        "claimable": {"threefold": False, "fiftyMove": False},
        "claimMoves": {"threefold": [], "fiftyMove": []},
    }
    messages = {
        "checkmate": "انتهت المباراة بكش مات",
        "stalemate": "وصلت المباراة إلى جمود",
        "dead_position": "تعادل تلقائي: وضعية ميتة",
        "fivefold_repetition": "تعادل تلقائي: تكررت الوضعية خمس مرات",
        "seventyfive_moves": "تعادل تلقائي: اكتملت خمس وسبعون نقلة لكل لاعب دون أخذ أو تحريك بيدق",
        "threefold_claim": "تم قبول مطالبة التعادل بالتكرار الثلاثي",
        "fifty_moves_claim": "تم قبول مطالبة التعادل بقاعدة الخمسين نقلة",
        "draw_claimed_by_engine": "طالب المحرك بالتعادل وفق قواعد المباراة",
    }
    return {
        "fen": pos.to_fen(),
        "startFen": start_fen,
        "history": normalized,
        "moves": normalized,
        "status": status,
        "message": messages.get(status),
        "claimable": legacy_claims["claimable"],
        "claimMoves": legacy_claims["claimMoves"],
        "claim": claim,
        "announcedMove": restored_announced_move,
        "drawClaimedByEngine": validated_claim if engine_claim_status else None,
    }


def best_move_score_text(score: dict) -> str:
    """Describe UCI scores relative to the side to move, including black-to-move roots."""
    if score.get("kind") == "mate":
        value = int(score["value"])
        if value > 0:
            return f"مات لصالح صاحب الدور خلال {value} نقلة"
        if value == 0:
            return "نتيجة مات غير حاسمة (0)"
        return f"مات ضد صاحب الدور خلال {abs(value)} نقلة"
    return f"{int(score['value']) / 100:+.2f}"


def _validated_pv(position: Position, pv: list[str]) -> list[str]:
    """Return only a sequentially legal PV that stops at any automatic result."""
    cursor = clone_position(position)
    validated = []
    for token in pv:
        if cursor.automatic_draw_status() is not None:
            break
        if not isinstance(token, str):
            break
        move = uci_to_move(cursor, token)
        if move is None:
            break
        cursor.make_move(move)
        validated.append(token)
    return validated


def _comparison_score_difference(best_score: dict, alternative_score: dict) -> dict | None:
    """Describe a score gap only when both MultiPV scores are directly comparable."""
    best_kind = best_score.get("kind")
    alternative_kind = alternative_score.get("kind")
    best_value = best_score.get("value")
    alternative_value = alternative_score.get("value")

    if best_kind == alternative_kind == "cp":
        gap = best_value - alternative_value
        if gap < 0:
            return None
        text = (
            "لا يظهر فرق تقييمي بين الخطين عند هذا العمق."
            if gap == 0 else
            f"تقييم البديل أقل من تقييم النقلة المختارة بمقدار {gap} سنتيبيدق "
            f"({gap / 100:.2f} بيدق) في هذا البحث."
        )
        return {"kind": "cp", "value": gap, "text": text}

    if best_kind == alternative_kind == "mate":
        if best_value > 0 and alternative_value > 0:
            gap = alternative_value - best_value
            if gap < 0:
                return None
            text = (
                "يعرض الخطان مسافة مات متساوية لصالح صاحب الدور."
                if gap == 0 else
                f"يؤخر خط البديل المات لصالح صاحب الدور بنحو {gap} نقلة مقارنة بالخط الأول."
            )
            return {"kind": "mate_distance", "value": gap, "text": text}
        if best_value < 0 and alternative_value < 0:
            gap = abs(best_value) - abs(alternative_value)
            if gap < 0:
                return None
            text = (
                "يعرض الخطان مسافة مات متساوية ضد صاحب الدور."
                if gap == 0 else
                f"يسمح خط البديل بمات ضد صاحب الدور أسرع بنحو {gap} نقلة؛ "
                "والخط الأول يطيل المقاومة وفق هذا البحث."
            )
            return {"kind": "mate_distance", "value": gap, "text": text}

    return {
        "kind": "incomparable",
        "value": None,
        "text": (
            "اختلف نوع التقييم بين الخطين؛ لذلك لا نحسب فرقاً رقمياً بين CP ونتيجة المات. "
            "تُعرض كل نتيجة بنوعها فقط."
        ),
    }


def _build_best_move_comparison(
    position: Position,
    infos: dict,
    bestmove: str,
    requested_depth: int,
    requested_lines: int,
) -> dict:
    """Expose only two distinct, legal, same-depth, correctly ranked MultiPV lines."""
    if requested_lines < 2:
        return {
            "available": False,
            "status": "no_competitor",
            "note": "لا توجد نقلة قانونية ثانية للمقارنة في هذه الوضعية.",
        }
    if not isinstance(infos, dict):
        infos = {}

    first = infos.get(1)
    second = infos.get(2)
    if not isinstance(first, dict) or not isinstance(second, dict):
        return {
            "available": False,
            "status": "incomplete",
            "note": "لم يكتمل خطان من MultiPV؛ لذلك لم نعرض مقارنة تخمينية.",
        }

    common_depth = first.get("depth")
    if (
        type(common_depth) is not int
        or not 0 < common_depth <= requested_depth
        or type(second.get("depth")) is not int
        or second.get("depth") != common_depth
    ):
        return {
            "available": False,
            "status": "depth_mismatch",
            "note": "لم تتوفر نتيجتا بحث مكتملتان بالعمق نفسه؛ أُخفيت المقارنة.",
        }

    candidates = []
    for rank, info in ((1, first), (2, second)):
        if type(info.get("multipv")) is not int or info.get("multipv") != rank:
            return {
                "available": False,
                "status": "rank_mismatch",
                "note": "ترتيب خطوط MultiPV غير متسق؛ أُخفيت المقارنة.",
            }
        raw_pv = info.get("pv")
        score = info.get("score")
        if (
            not isinstance(raw_pv, list)
            or not raw_pv
            or not isinstance(raw_pv[0], str)
            or not isinstance(score, dict)
            or score.get("kind") not in ("cp", "mate")
            or not isinstance(score.get("value"), int)
            or isinstance(score.get("value"), bool)
            or (score.get("kind") == "mate" and score.get("value") == 0)
        ):
            return {
                "available": False,
                "status": "invalid_line",
                "note": "بيانات أحد الخطين ناقصة أو ملتبسة؛ أُخفيت المقارنة.",
            }

        token = raw_pv[0]
        move = uci_to_move(position, token)
        validated_pv = _validated_pv(position, raw_pv)
        if (
            move is None
            or len(validated_pv) != len(raw_pv)
            or validated_pv[0] != token
        ):
            return {
                "available": False,
                "status": "illegal_line",
                "note": "لم يجتز أحد الخطين التحقق القانوني الكامل؛ أُخفيت المقارنة.",
            }

        try:
            score_order_key(score)
        except ValueError:
            return {
                "available": False,
                "status": "invalid_score",
                "note": "تعذر ترتيب نتيجة أحد الخطين بثقة؛ أُخفيت المقارنة.",
            }

        candidates.append({
            "rank": rank,
            "uci": token,
            "score": dict(score),
            "scoreText": best_move_score_text(score),
            "depth": common_depth,
            "pv": validated_pv,
            "reply": validated_pv[1] if len(validated_pv) > 1 else None,
            "facts": move_facts(position, move),
        })

    if candidates[0]["uci"] != bestmove:
        return {
            "available": False,
            "status": "bestmove_mismatch",
            "note": "لم يطابق أفضل خط MultiPV النقلة النهائية التي أعادها المحرك؛ أُخفيت المقارنة.",
        }
    if score_order_key(candidates[0]["score"]) < score_order_key(candidates[1]["score"]):
        return {
            "available": False,
            "status": "score_order_mismatch",
            "note": "ترتيب الخطين لا يطابق ترتيب التقييم؛ أُخفيت المقارنة.",
        }

    difference = _comparison_score_difference(
        candidates[0]["score"], candidates[1]["score"]
    )
    if difference is None:
        return {
            "available": False,
            "status": "score_order_mismatch",
            "note": "تعذر إثبات اتساق الفارق بين الخطين؛ أُخفيت المقارنة.",
        }

    return {
        "available": True,
        "status": "complete",
        "method": "MultiPV",
        "depth": common_depth,
        "alternative": candidates[1],
        "difference": difference,
        "note": (
            "هذه مقارنة بين أفضل خطين أعادهما المحرك في بحث واحد وبالعمق نفسه. "
            "فرق التقييم يثبت تفضيل المحرك في هذا البحث، ولا يثبت وحده سبباً تكتيكياً "
            "أو خطة استراتيجية."
        ),
    }


def best_move_payload(payload: dict) -> dict:
    """Analyse every legal root move and return only a legal, internally matched result."""
    fen = payload.get("fen", START_FEN)
    if not isinstance(fen, str):
        raise ValueError("fen must be a string")
    depth = parse_request_depth(payload, DEFAULT_DEPTH)
    client_id, request_id = request_identity(payload)
    start_fen = _request_start_fen(payload)
    pos, history = _game_position(fen, _payload_history(payload), start_fen)
    if _game_context_enabled(payload):
        _require_game_session(
            payload, pos.to_fen(), start_fen, history, allow_terminal=False
        )

    terminal = pos.automatic_draw_status()
    legal_moves = pos.legal_moves()
    if terminal is None and not legal_moves:
        terminal = "checkmate" if pos.in_check() else "stalemate"
    if terminal is not None:
        terminal_text = {
            "checkmate": "كش مات: لا توجد نقلة قانونية.",
            "stalemate": "جمود: لا توجد نقلة قانونية.",
            "dead_position": "تعادل تلقائي: وضعية ميتة.",
            "fivefold_repetition": "تعادل تلقائي: التكرار الخماسي.",
            "seventyfive_moves": "تعادل تلقائي: قاعدة الخمس والسبعين نقلة.",
        }.get(terminal, "الوضعية منتهية؛ لا يلزم إجراء بحث.")
        return {
            "stale": False, "fen": pos.to_fen(), "startFen": start_fen, "terminal": terminal,
            "terminalText": terminal_text, "requestedDepth": depth, "depthReached": False, "depth": 0,
            "bestMove": None, "uci": None, "from": None, "to": None,
            "promotion": None, "score": None, "scoreText": None, "pv": [],
            "reason": None, "comparison": None, "source": "PyChess UCI", "warning": None,
            "nodes": None, "nps": None, "elapsedMs": 0, "stopReason": "not_searched",
        }

    claim_options = pos.draw_claim_options()
    # A position with one legal root move naturally uses MultiPV=1 and permits
    # Syzygy root probing. Multi-line comparisons deliberately bypass root
    # probing (Searcher gates it on multipv == 1); leaf WDL probing remains
    # active inside the search for eligible child positions.
    requested_lines = min(MAX_BEST_MOVE_COMPARISON_LINES, len(legal_moves))
    search = ENGINE.best_move_analysis(
        pos.to_fen(), depth=depth, client_id=client_id,
        request_id=request_id, history=history, start_fen=start_fen,
        multipv=requested_lines,
    )
    # The game may have ended in another request or tab while the engine was
    # searching. Revalidate the same session/fingerprint before publishing any
    # result so a previously active board cannot receive a stale recommendation.
    if _game_context_enabled(payload):
        _require_game_session(
            payload, pos.to_fen(), start_fen, history, allow_terminal=False
        )
    telemetry = {
        "nodes": search.get("nodes"),
        "nps": search.get("nps"),
        "elapsedMs": search.get("elapsedMs"),
        "stopReason": search.get("stopReason"),
    }
    bestmove = search.get("bestmove")
    if not bestmove:
        raise RuntimeError("Engine did not return a best move for a non-terminal position")
    move = uci_to_move(pos, bestmove)
    if move is None:
        raise RuntimeError("Engine returned a move that is not legal in the supplied position")

    info = search.get("info") or {}
    raw_pv = info.get("pv") if isinstance(info, dict) else None
    score = info.get("score") if isinstance(info, dict) else None
    validated_pv = _validated_pv(pos, raw_pv) if isinstance(raw_pv, list) else []
    ambiguous_mate_zero = (
        isinstance(score, dict)
        and score.get("kind") == "mate"
        and score.get("value") == 0
    )
    score_valid = (
        isinstance(score, dict)
        and score.get("kind") in ("cp", "mate")
        and isinstance(score.get("value"), int)
        and not isinstance(score.get("value"), bool)
        and not ambiguous_mate_zero
    )
    syzygy_root_result = (
        isinstance(info, dict)
        and info.get("source") == "syzygy_root"
        and type(info.get("depth")) is int
        and info["depth"] == 0
    )
    line_matches = (
        bool(raw_pv)
        and raw_pv[0] == bestmove
        and len(validated_pv) == len(raw_pv)
        and score_valid
        and (
            syzygy_root_result
            or (type(info.get("depth")) is int and 1 <= info["depth"] <= depth)
        )
        and type(info.get("multipv", 1)) is int
        and info.get("multipv", 1) == 1
    )
    if not line_matches:
        score = None
        validated_pv = []
        actual_depth = 0
        score_label = None
        warning = (
            "أعاد المحرك نتيجة mate=0 ملتبسة من الوضعية الجذرية؛ أُخفي التقييم والخط الرئيسي "
            "لأن الصفر لا يحدد مسافة مات صالحة لهذا الشرح."
            if ambiguous_mate_zero else
            "أعاد المحرك نقلة قانونية، لكن بيانات التقييم والخط الرئيسي لم تتطابق "
            "معها أو لم تجتز التحقق؛ أُخفيت هذه البيانات منعًا لعرض نتيجة مضللة."
        )
    else:
        actual_depth = info["depth"]
        score_label = best_move_score_text(score)
        warning = None

    depth_reached = actual_depth == depth
    # A verified depth-0 Syzygy root result is a solved tablebase result, not
    # a partial iterative-deepening search. Preserve its existing clean status.
    depth_warning = None
    if not depth_reached and not syzygy_root_result:
        depth_warning = (
            f"لم يصل البحث إلى العمق المطلوب {depth}؛ "
            f"آخر عمق مكتمل هو {actual_depth}."
        )
        warning = f"{warning} {depth_warning}" if warning else depth_warning

    claim_preferred = bool(claim_options) and line_matches and (
        (score["kind"] == "cp" and score["value"] <= 0)
        or (score["kind"] == "mate" and score["value"] < 0)
    )
    if not line_matches or claim_preferred:
        if not line_matches:
            if ambiguous_mate_zero:
                message = (
                    "أعاد المحرك نتيجة mate=0 ملتبسة لا تحدد مسافة مات صالحة؛ "
                    "لذلك لا توجد نتيجة موثقة تبرر عرض النقلة الاحتياطية كأفضل نقلة."
                )
                if claim_options:
                    message = "أعاد المحرك نتيجة mate=0 ملتبسة، وتتوفر مطالبة قانونية بالتعادل؛ " \
                        "لذلك امتنع PyChess عن عرض النقلة الاحتياطية بوصفها أفضل نقلة."
            elif claim_options:
                message = (
                    "تتوفر مطالبة قانونية بالتعادل، كما أن بيانات البحث لم تجتز شروط التحقق؛ "
                    "لذلك امتنعنا عن عرض نقلة احتياطية بوصفها أفضل نقلة."
                )
            else:
                message = (
                    "لم تتوفر نتيجة بحث موثقة تطابق النقلة القانونية التي أعادها المحرك؛ "
                    "لذلك امتنع PyChess عن عرضها بوصفها أفضل نقلة."
                )
        else:
            message = (
                "تتوفر مطالبة قانونية بالتعادل، ولم يثبت البحث المكتمل نقلة تتفوق على قبولها. "
                "لذلك لم نعرض النقلة الاحتياطية التي قد يعيدها بروتوكول UCI على أنها أفضل نقلة."
            )
        if depth_warning:
            message += " " + depth_warning
        return {
            "stale": False,
            "fen": pos.to_fen(),
            "startFen": start_fen,
            "terminal": None,
            "noRecommendation": True,
            "decision": "draw_claim_available" if line_matches else "insufficient_search_evidence",
            "requestedDepth": depth,
            "depthReached": depth_reached,
            "depth": actual_depth,
            "bestMove": None,
            "uci": None,
            "from": None,
            "to": None,
            "promotion": None,
            "score": None,
            "scoreText": None,
            "pv": [],
            "reason": None,
            "explanation": None,
            "comparison": {
                "available": False,
                "status": "draw_claim_preferred" if line_matches else "search_unverified",
                "note": message,
            },
            "claimOptions": claim_options,
            "message": message,
            "source": "PyChess UCI",
            "warning": message,
            **telemetry,
        }

    explanation = build_move_explanation(pos, move, validated_pv, score, actual_depth)
    if ambiguous_mate_zero:
        explanation["scoreWarning"] = warning
    comparison = _build_best_move_comparison(
        pos, search.get("infos"), bestmove, depth, requested_lines
    )

    return {
        "stale": False,
        "fen": pos.to_fen(),
        "startFen": start_fen,
        "terminal": None,
        "requestedDepth": depth,
        "depthReached": depth_reached,
        "depth": actual_depth,
        "bestMove": bestmove,
        "uci": bestmove,
        "from": bestmove[:2],
        "to": bestmove[2:4],
        "promotion": bestmove[4:] if len(bestmove) == 5 else None,
        "score": score,
        "scoreText": score_label,
        "pv": validated_pv,
        "reason": move_facts(pos, move),
        "explanation": explanation,
        "comparison": comparison,
        "source": "Syzygy tablebase" if syzygy_root_result else "PyChess UCI",
        "warning": warning,
        **telemetry,
    }


def new_game_payload(payload: dict) -> dict:
    """Create an explicit new game session from a declared legal starting FEN."""
    if not _game_context_enabled(payload):
        raise ValueError("new-game requires gameContext=true")
    client_id = _game_session_client_id(payload)
    start_fen = _request_start_fen(payload)
    pos = Position(start_fen, strict_fen=True)
    status = automatic_game_status(pos)
    if status is not None:
        raise ValueError("A new game cannot start from an automatically finished position")
    _remember_game_session(
        {"gameContext": True, "clientId": client_id},
        pos.to_fen(),
        start_fen,
        [],
        None,
        None,
        force_new_revision=True,
    )
    return {
        "fen": pos.to_fen(),
        "startFen": start_fen,
        "history": [],
        "moves": [],
        "status": None,
        "gameClaim": None,
        "claimOptions": pos.draw_claim_options(),
    }


def game_status_payload(payload: dict) -> dict:
    fen = payload.get("fen", START_FEN)
    if not isinstance(fen, str):
        raise ValueError("fen must be a string")
    start_fen = _request_start_fen(payload)
    pos, history = _game_position(fen, _payload_history(payload), start_fen)
    if _game_context_enabled(payload):
        with _GAME_SESSION_LOCK:
            if not isinstance(history, list):
                raise GameSessionError("لا يمكن توثيق مباراة دون سجل نقلات كامل.")
            fingerprint = _game_session_fingerprint(pos.to_fen(), start_fen, history)
            client_id = _game_session_client_id(payload)
            existing = _lookup_game_session(client_id)
            status_hint = payload.get("gameStatus")
            claim_record = payload.get("gameClaim")

            if existing is not None:
                if existing["fingerprint"] != fingerprint:
                    raise GameSessionError(
                        "الوضعية أو سجل النقلات لا يطابق آخر حالة سجّلها الخادم؛ "
                        "استخدم التراجع أو ابدأ مباراة جديدة صراحةً."
                    )
                if existing["status"] is not None and claim_record is None:
                    if status_hint not in (None, existing["status"]):
                        raise GameSessionError("لا يمكن تغيير نتيجة مباراة نهائية من العميل.")
                    status, normalized_claim = _resolve_game_outcome(
                        pos, status_hint=existing["status"], claim_record=existing["claim"]
                    )
                else:
                    status, normalized_claim = _resolve_game_outcome(
                        pos, status_hint=status_hint, claim_record=claim_record
                    )
                    if status != existing["status"] or normalized_claim != existing["claim"]:
                        raise GameSessionError("لا يمكن إنشاء أو محو مطالبة تعادل عبر فحص الحالة.")
            else:
                if claim_record is not None or status_hint in (
                    "threefold_repetition", "threefold_claim", "fifty_moves", "fifty_moves_claim",
                    "draw_claimed_by_engine",
                ):
                    raise GameSessionError(
                        "لا يمكن استعادة مطالبة تعادل نهائية من بيانات العميل وحدها؛ يلزم سجل جلسة موثوق."
                    )
                status, normalized_claim = _resolve_game_outcome(
                    pos, status_hint=status_hint, claim_record=None
                )

            _remember_game_session(
                payload, pos.to_fen(), start_fen, history, status, normalized_claim
            )
            return {
                "fen": pos.to_fen(),
                "startFen": start_fen,
                "history": history,
                "moves": history,
                "status": status,
                "gameClaim": normalized_claim,
                "claimOptions": pos.draw_claim_options() if status is None else [],
            }

    return {
        "fen": pos.to_fen(),
        "startFen": start_fen,
        "history": history,
        "moves": history,
        **_game_status(pos),
    }



def undo_payload(payload: dict) -> dict:
    """Undo the previous human/engine turn after validating the complete game record."""
    fen = payload.get("fen", START_FEN)
    if not isinstance(fen, str):
        raise ValueError("fen must be a string")
    start_fen = _request_start_fen(payload)
    if "history" not in payload or payload.get("history") is None:
        raise ValueError("Cannot undo safely without the complete move history")
    current, history = _game_position(fen, payload.get("history"), start_fen)
    session = None
    if _game_context_enabled(payload):
        session = _require_game_session(
            payload, current.to_fen(), start_fen, history, allow_terminal=True
        )
    if not history:
        raise ValueError("There are no moves to undo")

    # A human draw claim consumes no move: undo cancels the claim and resumes
    # from the exact same FEN/history. An engine claim follows White's move
    # without Black replying, so that one human ply is undone.
    human_claim = session is not None and session["status"] in (
        "threefold_repetition", "fifty_moves"
    )
    plies_to_undo = 0 if human_claim else (2 if current.turn == "w" else 1)
    if len(history) < plies_to_undo:
        raise ValueError("The recorded history does not contain enough moves to undo")
    restored_history = history if plies_to_undo == 0 else history[:-plies_to_undo]
    restored, normalized_history = replay_game_history(
        restored_history, start_fen=start_fen,
    )
    game = _game_status(restored)
    return {
        "fen": restored.to_fen(),
        "startFen": start_fen,
        "history": normalized_history,
        "pliesUndone": plies_to_undo,
        "status": game["status"],
        "claimOptions": game["claimOptions"],
        "gameClaim": None,
        "message": (
            "أُلغيت مطالبة التعادل؛ استُعيد اللعب من الوضعية نفسها."
            if plies_to_undo == 0
            else (
                "تم التراجع عن آخر دور كامل: نقلة اللاعب ورد المنافس الأسود."
                if plies_to_undo == 2
                else "تم التراجع عن نقلة اللاعب الأخيرة؛ لم يصدر رد من المنافس الأسود."
            )
        ),
    }


def claim_draw_payload(payload: dict) -> dict:
    fen = payload.get("fen", START_FEN)
    legacy = "kind" in payload or "intendedMove" in payload
    raw_claim = payload.get("claim", payload.get("kind", ""))
    move = payload.get("move", payload.get("intendedMove"))
    if not isinstance(fen, str):
        raise ValueError("fen must be a string")
    if isinstance(raw_claim, dict):
        move = raw_claim.get("move", raw_claim.get("intendedMove", move))
        raw_claim = raw_claim.get("claim", raw_claim.get("kind", ""))
        legacy = True
    if not isinstance(raw_claim, str):
        raise ValueError("claim must be a string")
    claim = {
        "threefold": "threefold_repetition",
        "fiftyMove": "fifty_moves",
    }.get(raw_claim, raw_claim)
    if not isinstance(claim, str) or claim not in ("threefold_repetition", "fifty_moves"):
        raise ValueError("Unsupported draw claim")
    if move is not None and not isinstance(move, str):
        raise ValueError("move must be a UCI string")

    start_fen = _request_start_fen(payload)
    pos, history = _game_position(fen, _payload_history(payload), start_fen)
    if _game_context_enabled(payload):
        _require_game_session(
            payload, pos.to_fen(), start_fen, history, allow_terminal=False
        )
    if pos.turn != "w":
        raise DrawClaimError("Only the human player's turn can claim a draw")

    # Check the current position first. When a claim is announced by a move,
    # separately verify that the move is legal and does not end the game.
    if automatic_game_status(pos) is not None:
        raise DrawClaimError("The requested draw claim is not available in this position")
    if move is None:
        available = any(
            option["claim"] == claim and option["move"] is None
            for option in pos.draw_claim_options()
        )
    else:
        announced = uci_to_move(pos, move)
        if announced is None:
            raise DrawClaimError("The announced move is not legal")
        undo = pos.make_move(announced)
        try:
            announced_status = automatic_game_status(pos)
            if announced_status is not None:
                raise DrawClaimError("لا تتوفر شروط المطالبة بعد نقلة تنهي المباراة")
            available = (
                pos.is_threefold() if claim == "threefold_repetition"
                else pos.halfmove >= 100
            )
        finally:
            pos.unmake_move(announced, undo)

    if not available:
        raise DrawClaimError("The requested draw claim is not available in this position")

    if legacy:
        kind = "threefold" if claim == "threefold_repetition" else "fiftyMove"
        status = "threefold_claim" if claim == "threefold_repetition" else "fifty_moves_claim"
        claim_record = {"kind": kind, "intendedMove": move}
        message = (
            "تم قبول مطالبة التعادل بالتكرار الثلاثي"
            if claim == "threefold_repetition"
            else "تم قبول مطالبة التعادل بقاعدة الخمسين نقلة"
        )
        return {
            "fen": pos.to_fen(),
            "startFen": start_fen,
            "history": history,
            "moves": history,
            "status": status,
            "claim": claim_record,
            "message": message,
            **draw_claim_options(pos),
        }

    return {
        "fen": pos.to_fen(),
        "startFen": start_fen,
        "history": history,
        "status": claim,
        "claim": claim,
        "announcedMove": move,
        "message": (
            "تم قبول مطالبة التعادل بالتكرار الثلاثي"
            if claim == "threefold_repetition"
            else "تم قبول مطالبة التعادل بقاعدة الخمسين نقلة"
        ),
        "claimOptions": [],
    }

def _reject_continuation_after_claim(
    pos: Position,
    claim_record,
    announced_move=None,
    *,
    engine_claim: bool = False,
):
    """Revalidate a saved claim and prevent moves after a claimed terminal draw."""
    if claim_record is None:
        if announced_move is not None:
            raise ValueError("announcedMove requires a saved draw claim")
        return
    _saved_draw_claim_details(
        pos, claim_record, announced_move, engine_claim=engine_claim
    )
    raise ValueError("Cannot continue after a previously claimed draw")


def play_payload(payload: dict) -> dict:
    fen = payload.get("fen", START_FEN)
    uci = payload.get("move", "")
    if not isinstance(fen, str) or not isinstance(uci, str):
        raise ValueError("fen and move must be strings")
    opponent_level = parse_opponent_level(payload)
    client_id, request_id = request_identity(payload)
    start_fen = _request_start_fen(payload)
    pos, history = _game_position(fen, _payload_history(payload), start_fen)
    session_revision = None
    if _game_context_enabled(payload):
        session = _require_game_session(
            payload, pos.to_fen(), start_fen, history, allow_terminal=False
        )
        session_revision = session["revision"]
    engine_claim_status = payload.get("status") == "draw_claimed_by_engine"
    claim_record = (
        payload.get("drawClaimedByEngine", payload.get("claim"))
        if engine_claim_status else payload.get("claim")
    )
    announced_move = payload.get("announcedMove")
    if engine_claim_status and announced_move is not None:
        raise ValueError("Engine draw claims must keep their announced move in the claim record")
    claimed_statuses = {
        "threefold_claim", "fifty_moves_claim",
        "threefold_repetition", "fifty_moves",
        "draw_claimed_by_engine",
    }
    if claim_record is None and payload.get("status") in claimed_statuses:
        raise ValueError("A saved draw claim record is required")
    _reject_continuation_after_claim(
        pos,
        claim_record,
        announced_move,
        engine_claim=engine_claim_status,
    )
    terminal = pos.automatic_draw_status()
    if terminal is not None:
        raise GameFinishedError(terminal)
    if pos.turn != "w":
        raise ValueError("وضع اللعب الحالي مخصص للاعب الأبيض ضد المحرك الأسود")
    move = uci_to_move(pos, uci)
    if move is None:
        raise ValueError("Illegal move")

    canonical_human_move = move_to_uci(move)
    pos.make_move(move)
    next_history = None if history is None else history + [canonical_human_move]
    status = pos.automatic_draw_status()
    engine_move = None
    draw_claimed_by_engine = None
    engine_analysis = None
    engine_telemetry = {
        "nodes": None, "nps": None, "elapsedMs": 0, "stopReason": "not_searched",
    }

    if status is None:
        black_claims = pos.draw_claim_options()
        engine_history = None if next_history is None else list(next_history)
        if black_claims:
            engine_analysis = ENGINE.best_move_analysis_for_level(
                pos.to_fen(), level=opponent_level,
                client_id=client_id, request_id=request_id,
                history=engine_history, start_fen=start_fen,
            )
            engine_move = engine_analysis.get("move") or engine_analysis.get("bestmove")
            # Draw claims remain controller decisions. Only a complete, legal
            # rank-1 line at the selected profile's exact depth can justify one.
            info = engine_analysis.get("info")
            score = info.get("score") if isinstance(info, dict) else None
            score_valid = (
                engine_analysis.get("multipv_complete") is True
                and _valid_opponent_score(score)
                and type(info.get("depth")) is int
                and info["depth"] == OPPONENT_PROFILES[opponent_level]["depth"]
                and type(info.get("multipv", 1)) is int
                and info.get("multipv", 1) == 1
                and isinstance(info.get("pv"), list) and bool(info["pv"])
                and info["pv"][0] == engine_analysis.get("bestmove")
            )
            if score_valid and (
                (score["kind"] == "cp" and score["value"] <= 0)
                or (score["kind"] == "mate" and score["value"] < 0)
            ):
                draw_claimed_by_engine = black_claims[0]
                engine_move = None
                status = "draw_claimed_by_engine"
        else:
            clear_telemetry = getattr(ENGINE, "clear_last_search_telemetry", None)
            if callable(clear_telemetry):
                clear_telemetry()
            engine_move = ENGINE.best_move_for_level(
                pos.to_fen(), level=opponent_level,
                client_id=client_id, request_id=request_id,
                history=engine_history, start_fen=start_fen,
            )
            read_telemetry = getattr(ENGINE, "last_search_telemetry", None)
            if callable(read_telemetry):
                engine_telemetry = read_telemetry()

        if status is None:
            if not engine_move:
                raise RuntimeError("Engine did not return a legal reply for a non-terminal position")
            reply = uci_to_move(pos, engine_move)
            if reply is None:
                raise RuntimeError("Engine returned a move that is not legal in the current position")
            pos.make_move(reply)
            if next_history is not None:
                next_history.append(engine_move)
            status = pos.automatic_draw_status()

    game = _game_status(pos) if status is None else {"status": status, "claimOptions": []}
    legacy_draws = draw_claim_options(pos) if status is None else {
        "claimable": {"threefold": False, "fiftyMove": False},
        "claimMoves": {"threefold": [], "fiftyMove": []},
    }
    messages = {
        "checkmate": "انتهت المباراة بكش مات",
        "stalemate": "وصلت المباراة إلى جمود",
        "dead_position": "تعادل تلقائي: وضعية ميتة لا يمكن فيها فرض كش مات",
        "fivefold_repetition": "تعادل تلقائي: تكررت الوضعية خمس مرات",
        "seventyfive_moves": "تعادل تلقائي: اكتملت خمس وسبعون نقلة لكل لاعب دون أخذ أو تحريك بيدق",
        "draw_claimed_by_engine": "طالب المحرك بالتعادل وفق قواعد المباراة",
    }
    response = {
        "fen": pos.to_fen(),
        "startFen": start_fen,
        "history": next_history,
        "moves": next_history,
        "humanMove": canonical_human_move,
        "engineMove": engine_move,
        "opponentLevel": opponent_level,
        "nodes": engine_analysis.get("nodes") if engine_analysis else engine_telemetry.get("nodes"),
        "nps": engine_analysis.get("nps") if engine_analysis else engine_telemetry.get("nps"),
        "elapsedMs": engine_analysis.get("elapsedMs", 0) if engine_analysis else engine_telemetry.get("elapsedMs", 0),
        "stopReason": engine_analysis.get("stopReason", "not_searched") if engine_analysis else engine_telemetry.get("stopReason", "not_searched"),
        "status": status,
        "message": messages.get(status),
        "drawClaimedByEngine": draw_claimed_by_engine,
        "claimOptions": game.get("claimOptions", []),
        "halfmoveClock": pos.halfmove,
        "repetitionCount": pos.repetition_count(),
        "claimable": legacy_draws["claimable"],
        "claimMoves": legacy_draws["claimMoves"],
    }
    if session_revision is not None:
        response["_expectedSessionRevision"] = session_revision
    return response


class Handler(BaseHTTPRequestHandler):
    server_version = "PyChessEducationalArrows/0.1"
    REQUEST_BODY_READ_TIMEOUT_SECONDS = 5.0

    def setup(self):
        super().setup()
        # Bound slow headers and request bodies so one local client cannot pin
        # a handler thread indefinitely while advertising a small Content-Length.
        self.connection.settimeout(self.REQUEST_BODY_READ_TIMEOUT_SECONDS)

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

    def _session_token_allowed(self) -> bool:
        if not getattr(self.server, "require_session_token", False):
            return True
        expected = getattr(self.server, "session_token", None)
        supplied_values = self.headers.get_all("X-PyChess-Token", [])
        if (
            not isinstance(expected, str)
            or re.fullmatch(r"[A-Za-z0-9_-]{43}", expected) is None
            or len(supplied_values) != 1
        ):
            return False
        supplied = supplied_values[0]
        if not isinstance(supplied, str) or re.fullmatch(r"[A-Za-z0-9_-]{43}", supplied) is None:
            return False
        return hmac.compare_digest(supplied, expected)

    def do_GET(self):
        path = urlparse(self.path).path
        if not self._local_headers_allowed():
            self._json(403, {"error": "Host or Origin is not permitted"})
            return
        if path.startswith("/api/") and not self._session_token_allowed():
            self._json(403, {"error": "A valid local session token is required"})
            return
        static = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/app.js": ("app.js", "text/javascript; charset=utf-8"),
            "/style.css": ("style.css", "text/css; charset=utf-8"),
        }
        if path == "/api/health":
            with ENGINE.state_lock:
                search_busy = ENGINE.busy
                search_phase = ENGINE.search_phase
            health = {
                "ok": True,
                "engine": "PyChess UCI",
                "source": "repository snapshot v5.4.5",
                "searchBusy": search_busy,
                "searchPhase": search_phase,
            }
            if os.environ.get("PYCHESS_TEST_DIAGNOSTICS") == "1":
                health["testDiagnostics"] = ENGINE.test_diagnostics()
            self._json(200, health)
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
        if path not in ("/api/legal", "/api/analyze", "/api/best-move", "/api/play", "/api/undo", "/api/cancel", "/api/status", "/api/game-state", "/api/claim", "/api/new-game"):
            self._json(404, {"error": "Not found"})
            return
        if not self._local_headers_allowed():
            self._json(403, {"error": "Host or Origin is not permitted"})
            return
        if not self._session_token_allowed():
            self._json(403, {"error": "A valid local session token is required"})
            return
        if self.headers.get_content_type() != "application/json":
            self._json(415, {"error": "Content-Type must be application/json"})
            return
        raw_length = self.headers.get("Content-Length")
        if raw_length is None or re.fullmatch(r"[0-9]+", raw_length) is None:
            self._json(400, {"error": "Invalid request size"})
            return
        # Normalize leading zeroes and compare decimal strings before int().
        # This bounds conversion cost even for hostile multi-thousand-digit values.
        normalized_length = raw_length.lstrip("0") or "0"
        maximum_length = str(MAX_REQUEST_BYTES)
        if (
            len(normalized_length) > len(maximum_length)
            or (
                len(normalized_length) == len(maximum_length)
                and normalized_length > maximum_length
            )
        ):
            self._json(413, {"error": "Request body is too large"})
            return
        length = int(normalized_length)
        if length < 1:
            self._json(400, {"error": "Invalid request size"})
            return
        try:
            try:
                raw_body = self.rfile.read(length)
            except socket.timeout:
                self.close_connection = True
                try:
                    self._json(408, {"error": "Timed out while reading request body"})
                except OSError:
                    pass
                return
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
            elif path == "/api/best-move":
                try:
                    result = best_move_payload(payload)
                except GameFinishedError as exc:
                    self._json(409, {
                        "finished": True,
                        "status": exc.status,
                        "error": "انتهت المباراة؛ لا توجد نقلة تالية للتحليل.",
                    })
                    return
                except GameSessionError as exc:
                    self._json(409, {"sessionInvalid": True, "error": str(exc)})
                    return
                self._json(409 if result.get("stale") else 200, result)
            elif path == "/api/status":
                try:
                    self._json(200, game_status_payload(payload))
                except GameSessionError as exc:
                    self._json(409, {"sessionInvalid": True, "error": str(exc)})
            elif path == "/api/new-game":
                try:
                    self._json(200, new_game_payload(payload))
                except GameSessionError as exc:
                    self._json(409, {"sessionInvalid": True, "error": str(exc)})
            elif path == "/api/game-state":
                self._json(200, game_state_payload(payload))
            elif path == "/api/undo":
                try:
                    result = undo_payload(payload)
                    _record_game_session_response(payload, result)
                    self._json(200, result)
                except GameSessionError as exc:
                    self._json(409, {"sessionInvalid": True, "error": str(exc)})
                except GameFinishedError as exc:
                    self._json(409, {
                        "finished": True, "status": exc.status,
                        "error": "انتهت المباراة؛ تعذر التراجع من سجل غير مطابق.",
                    })
            elif path == "/api/claim":
                try:
                    result = claim_draw_payload(payload)
                    _record_game_session_response(payload, result)
                    self._json(200, result)
                except DrawClaimError as exc:
                    self._json(409, {"error": str(exc)})
                except GameSessionError as exc:
                    self._json(409, {"sessionInvalid": True, "error": str(exc)})
                except GameFinishedError as exc:
                    self._json(409, {"finished": True, "status": exc.status})
            else:
                try:
                    result = play_payload(payload)
                    _record_game_session_response(payload, result)
                    self._json(200, result)
                except GameFinishedError as exc:
                    self._json(409, {"finished": True, "status": exc.status,
                                     "error": "انتهت المباراة؛ ابدأ مباراة جديدة أو تراجع."})
                except GameSessionError as exc:
                    self._json(409, {"sessionInvalid": True, "error": str(exc)})
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
        except StaleRequestError as exc:
            self._json(409, {"stale": True, "error": str(exc)})
        except TimeoutError:
            LOGGER.warning("PyChess HTTP engine/API request timed out")
            self._json(504, {"error": "Engine request timed out"})
        except Exception:
            LOGGER.exception("Unhandled PyChess HTTP request failure")
            self._json(502, {"error": "Engine/API failure"})



class BoundedThreadingHTTPServer(ThreadingHTTPServer):
    """Threaded HTTP server with a hard cap on concurrent handler threads."""

    MAX_ACTIVE_REQUESTS = MAX_ACTIVE_HTTP_REQUESTS

    def __init__(self, *args, **kwargs):
        self._request_slots = threading.BoundedSemaphore(self.MAX_ACTIVE_REQUESTS)
        self._request_condition = threading.Condition()
        self._active_request_count = 0
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        if not self._request_slots.acquire(blocking=False):
            body = b'{"error":"Server is busy; retry shortly"}'
            response = (
                b"HTTP/1.1 503 Service Unavailable\r\n"
                b"Content-Type: application/json; charset=utf-8\r\n"
                + f"Content-Length: {len(body)}\r\n".encode("ascii")
                + b"Connection: close\r\nRetry-After: 1\r\n\r\n"
                + body
            )
            try:
                request.sendall(response)
            except OSError:
                pass
            finally:
                self.shutdown_request(request)
            return

        with self._request_condition:
            self._active_request_count += 1
        try:
            super().process_request(request, client_address)
        except BaseException:
            with self._request_condition:
                self._active_request_count -= 1
                self._request_condition.notify_all()
            self._request_slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            with self._request_condition:
                self._active_request_count -= 1
                self._request_condition.notify_all()
            self._request_slots.release()

    def server_close(self):
        # ThreadingMixIn does not join daemon request threads. Drain every
        # accepted handler before android_host.stop() closes/restarts the
        # shared EngineBridge, otherwise an old request could outlive its
        # session and observe a replacement engine session.
        try:
            super().server_close()
        finally:
            with self._request_condition:
                while self._active_request_count:
                    self._request_condition.wait()

def main():
    import argparse
    parser = argparse.ArgumentParser(description="PyChess Educational Arrows MVP")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if args.host not in ("127.0.0.1", "localhost"):
        parser.error("For safety, the MVP server only binds to localhost")
    import signal
    httpd = BoundedThreadingHTTPServer((args.host, args.port), Handler)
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
        # Stop the engine first so in-flight analysis handlers can unblock;
        # server_close() then drains those handlers before process exit.
        ENGINE.close()
        httpd.server_close()
        signal.signal(signal.SIGTERM, previous_sigterm)


if __name__ == "__main__":
    main()
