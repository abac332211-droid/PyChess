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
    gives_check = pos.in_check()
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
    """One serialized UCI process. New requests stop the prior search and invalidate its token."""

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

    def _pump_stdout(self, proc):
        try:
            for line in proc.stdout:
                self.output_queue.put(line.rstrip("\r\n"))
        finally:
            self.output_queue.put(None)

    def _write(self, command: str):
        with self.write_lock:
            proc = self.process
            if proc is None or proc.poll() is not None:
                raise RuntimeError("UCI engine process is not running")
            proc.stdin.write(command + "\n")
            proc.stdin.flush()

    def _next_line(self, timeout: float = 30.0) -> str:
        try:
            line = self.output_queue.get(timeout=timeout)
        except queue.Empty as exc:
            raise TimeoutError("Timed out waiting for the UCI engine") from exc
        if line is None:
            raise RuntimeError("UCI engine exited unexpectedly")
        return line

    def _ensure_started(self):
        if self.process is not None and self.process.poll() is None:
            return
        self.process = subprocess.Popen(
            [sys.executable, "-u", str(self.engine_path)],
            cwd=str(ROOT),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        self.output_queue = queue.Queue()
        self.reader_thread = threading.Thread(
            target=self._pump_stdout, args=(self.process,), daemon=True
        )
        self.reader_thread.start()
        self._write("uci")
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if self._next_line(max(0.1, deadline - time.monotonic())) == "uciok":
                break
        else:
            raise TimeoutError("UCI handshake did not complete")
        self._write("setoption name OwnBook value false")
        self._write("isready")
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if self._next_line(max(0.1, deadline - time.monotonic())) == "readyok":
                return
        raise TimeoutError("UCI engine did not become ready")

    def invalidate(self) -> int:
        with self.state_lock:
            self.generation += 1
            token = self.generation
            should_stop = self.busy
        if should_stop:
            try:
                self._write("stop")
            except RuntimeError:
                pass
        return token

    def _begin_request(self) -> int:
        return self.invalidate()

    def token_is_current(self, token: int) -> bool:
        with self.state_lock:
            return token == self.generation

    def _run_search(self, fen: str, depth: int, searchmoves: list[str] | None, multipv: int, expected_token: int):
        with self.search_lock:
            with self.state_lock:
                if expected_token != self.generation:
                    return expected_token, {}, "0000"
            self._ensure_started()
            started = False
            try:
                go = f"go depth {depth}"
                if searchmoves is not None:
                    go += " searchmoves " + " ".join(searchmoves)
                with self.write_lock:
                    with self.state_lock:
                        if expected_token != self.generation:
                            return expected_token, {}, "0000"
                        self.busy = True
                        started = True
                    proc = self.process
                    if proc is None or proc.poll() is not None:
                        raise RuntimeError("UCI engine process is not running")
                    proc.stdin.write(f"setoption name MultiPV value {max(1, min(64, multipv))}\n")
                    proc.stdin.write("position fen " + fen + "\n")
                    proc.stdin.write(go + "\n")
                    proc.stdin.flush()
                token = expected_token
                infos = {}
                bestmove = None
                deadline = time.monotonic() + 90
                while time.monotonic() < deadline:
                    line = self._next_line(max(0.1, deadline - time.monotonic()))
                    if line.startswith("info "):
                        parsed = parse_info_line(line)
                        if parsed is not None:
                            previous = infos.get(parsed["multipv"])
                            if previous is None or parsed["depth"] >= previous["depth"]:
                                infos[parsed["multipv"]] = parsed
                    elif line.startswith("bestmove "):
                        parts = line.split()
                        bestmove = parts[1] if len(parts) > 1 else "0000"
                        break
                if bestmove is None:
                    self._write("stop")
                    raise TimeoutError("UCI search did not return bestmove")
                return token, infos, bestmove
            finally:
                if started:
                    with self.state_lock:
                        self.busy = False

    def analyze_moves(self, fen: str, moves: list[tuple], depth: int) -> dict:
        token = self._begin_request()
        uci_moves = [move_to_uci(move) for move in moves]
        search_token, infos, bestmove = self._run_search(fen, depth, uci_moves, len(uci_moves), token)
        if search_token != token or not self.token_is_current(token):
            return {"stale": True, "generation": token}
        allowed = set(uci_moves)
        candidates = []
        for info in infos.values():
            if not info["pv"]:
                continue
            first = info["pv"][0]
            if first not in allowed:
                continue
            if any(item["uci"] == first for item in candidates):
                continue
            move = next((m for m in moves if move_to_uci(m) == first), None)
            if move is None:
                continue
            pos = Position(fen, strict_fen=True)
            candidates.append({
                "uci": first,
                "from": first[:2],
                "to": first[2:4],
                "promotion": first[4:] if len(first) == 5 else None,
                "score": info["score"],
                "scoreText": score_text(info["score"]),
                "depth": info["depth"],
                "pv": info["pv"],
                "reason": move_facts(pos, move),
            })
        candidates = classify_candidates(candidates)
        complete = len(candidates) == len(moves)
        return {
            "stale": False,
            "generation": token,
            "fen": fen,
            "depth": depth,
            "complete": complete,
            "bestmove": bestmove if bestmove in allowed else (candidates[0]["uci"] if candidates else None),
            "legalMoveCount": len(moves),
            "moves": candidates,
            "warning": None if complete else "المحرك لم يُرجع تقييمًا لكل النقلات في هذا البحث؛ لم تُنشأ أسهم للنقلات غير المقيمة.",
        }

    def best_move(self, fen: str, depth: int = 4) -> str | None:
        token = self._begin_request()
        search_token, _infos, bestmove = self._run_search(fen, depth, None, 1, token)
        if search_token != token or not self.token_is_current(token):
            return None
        return None if bestmove in ("0000", "(none)") else bestmove

    def close(self):
        proc = self.process
        if proc is None or proc.poll() is not None:
            return
        try:
            if self.busy:
                self._write("stop")
            self._write("quit")
            proc.wait(timeout=3)
        except Exception:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except Exception:
                proc.kill()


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
