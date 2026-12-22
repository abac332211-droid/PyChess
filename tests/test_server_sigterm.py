import http.client
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path


SERVER_WRAPPER = r'''
import json
import os
import sys
import threading
import time
from pathlib import Path
import educational_arrows.server as app

app.ENGINE.engine_path = Path(os.environ["PCHESS_SIGTERM_MOCK_ENGINE"])

class BlockingBodyHandler(app.Handler):
    def do_POST(self):
        if self.path.split("?", 1)[0] == "/api/legal":
            Path(os.environ["PCHESS_SIGTERM_BODY_READ"]).write_text(
                "reading", encoding="ascii"
            )
        super().do_POST()

app.Handler = BlockingBodyHandler
original_close = app.ENGINE.close

def observed_close():
    session = app.ENGINE.session
    close_errors = []

    def close_engine():
        try:
            original_close()
        except BaseException as exc:
            close_errors.append(exc)

    closer = threading.Thread(target=close_engine, name="observed-engine-close")
    closer.start()
    while True:
        with app.ENGINE.state_lock:
            committed = app.ENGINE.shutting_down
        if committed:
            break
        time.sleep(0.001)
    Path(os.environ["PCHESS_SIGTERM_CLOSING"]).write_text("closing", encoding="ascii")
    closer.join(timeout=8)
    if closer.is_alive():
        raise RuntimeError("Engine close did not finish")
    if close_errors:
        raise close_errors[0]
    if session is None:
        record = {"session_was_present": False}
    else:
        process = session["process"]
        reader = session["reader_thread"]
        record = {
            "session_was_present": True,
            "process_returncode": process.poll(),
            "stdin_closed": process.stdin.closed if process.stdin else True,
            "stdout_closed": process.stdout.closed if process.stdout else True,
            "reader_alive": reader.is_alive() if reader else False,
            "live_uci_reader_threads": [
                t.name for t in threading.enumerate()
                if t.name.startswith("uci-stdout-") and t.is_alive()
            ],
        }
    Path(os.environ["PCHESS_SIGTERM_RECORD"]).write_text(
        json.dumps(record), encoding="utf-8"
    )

app.ENGINE.close = observed_close
sys.argv = ["educational-arrows.server", "--port", os.environ["PCHESS_SIGTERM_PORT"]]
app.main()
'''


MOCK_UCI = r'''
import os
import sys

pid_path = os.environ["PCHESS_SIGTERM_UCI_PID"]
log_path = os.environ["PCHESS_SIGTERM_UCI_LOG"]
with open(pid_path, "w", encoding="ascii") as f:
    f.write(str(os.getpid()))

def log(line):
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(line + "\n")
        f.flush()

def emit(line):
    log("OUT:" + line)
    print(line, flush=True)

multipv = 1
for raw in sys.stdin:
    command = raw.strip()
    log("CMD:" + command)
    if command == "uci":
        emit("id name SigtermMock")
        emit("uciok")
    elif command.startswith("setoption name MultiPV value "):
        multipv = int(command.rsplit(" ", 1)[1])
    elif command == "isready":
        emit("readyok")
    elif command.startswith("go "):
        # Hold the search until the server receives SIGTERM and sends stop.
        pass
    elif command == "stop":
        for index, move in enumerate(("e2e4", "e2e3")[:multipv], 1):
            emit(f"info depth 1 multipv {index} score cp {60-index*10} pv {move}")
        emit("bestmove e2e4")
    elif command == "quit":
        break
'''


class TestServerSigtermLifecycle(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pychess-sigterm-")
        self.root = Path(self.temp.name)
        self.mock_engine = self.root / "mock_uci.py"
        self.mock_engine.write_text(MOCK_UCI, encoding="utf-8")
        self.record_path = self.root / "close-record.json"
        self.pid_path = self.root / "uci-pid"
        self.log_path = self.root / "uci.log"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]

        self.env = os.environ.copy()
        self.env.update({
            "PCHESS_SIGTERM_MOCK_ENGINE": str(self.mock_engine),
            "PCHESS_SIGTERM_RECORD": str(self.record_path),
            "PCHESS_SIGTERM_UCI_PID": str(self.pid_path),
            "PCHESS_SIGTERM_UCI_LOG": str(self.log_path),
            "PCHESS_SIGTERM_PORT": str(self.port),
            "PCHESS_SIGTERM_BODY_READ": str(self.root / "body-read"),
            "PCHESS_SIGTERM_CLOSING": str(self.root / "closing"),
        })
        self.server = subprocess.Popen(
            [sys.executable, "-c", SERVER_WRAPPER],
            cwd=Path(__file__).resolve().parents[1],
            env=self.env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def tearDown(self):
        if self.server.poll() is None:
            self.server.kill()
            self.server.wait(timeout=3)
        self.temp.cleanup()

    def wait_until(self, predicate, timeout=5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.server.poll() is not None:
                self.fail(f"HTTP server exited unexpectedly: {self.server.returncode}")
            if predicate():
                return
            time.sleep(0.02)
        self.fail("Timed out waiting for subprocess lifecycle event")

    def get_health(self):
        try:
            connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=0.3)
            connection.request("GET", "/api/health")
            response = connection.getresponse()
            response.read()
            connection.close()
            return response.status == 200
        except OSError:
            return False

    def test_sigterm_reaps_active_uci_child_and_reader_and_closes_pipes(self):
        self.wait_until(self.get_health)
        response_result = []

        def post_analyze():
            connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=8)
            payload = json.dumps({
                "fen": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
                "from": "e2", "depth": 5,
                "clientId": "sigterm-test", "requestId": 77,
            })
            try:
                connection.request(
                    "POST", "/api/analyze", payload,
                    {"Content-Type": "application/json", "Connection": "close"}
                )
                response = connection.getresponse()
                response_result.append((response.status, response.read()))
            except Exception as exc:
                response_result.append(exc)
            finally:
                connection.close()

        request_thread = threading.Thread(target=post_analyze, daemon=True)
        request_thread.start()
        self.wait_until(lambda: self.pid_path.exists())
        self.wait_until(lambda: self.log_path.exists() and "CMD:go " in self.log_path.read_text(encoding="utf-8"))

        uci_pid = int(self.pid_path.read_text(encoding="ascii"))
        self.server.send_signal(signal.SIGTERM)
        self.server.wait(timeout=8)
        request_thread.join(timeout=5)

        self.assertEqual(self.server.returncode, 0)
        self.assertFalse(request_thread.is_alive())
        self.assertTrue(self.record_path.exists())
        record = json.loads(self.record_path.read_text(encoding="utf-8"))
        self.assertTrue(record["session_was_present"], record)
        self.assertIsNotNone(record["process_returncode"], record)
        self.assertTrue(record["stdin_closed"], record)
        self.assertTrue(record["stdout_closed"], record)
        self.assertFalse(record["reader_alive"], record)
        self.assertEqual(record["live_uci_reader_threads"], [], record)

        with self.assertRaises(ProcessLookupError):
            os.kill(uci_pid, 0)

        log = self.log_path.read_text(encoding="utf-8")
        self.assertIn("CMD:stop", log)
        self.assertIn("OUT:bestmove e2e4", log)
        self.assertIn("CMD:quit", log)
        self.assertTrue(response_result, "active HTTP request should complete or be explicitly disconnected")
        if isinstance(response_result[0], tuple):
            self.assertIn(response_result[0][0], (200, 409))


    def test_sigterm_during_partial_http_body_returns_503_and_joins_handler(self):
        active_result = []

        def post_active_search():
            connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=8)
            payload = json.dumps({
                "fen": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
                "from": "e2", "depth": 5,
                "clientId": "sigterm-active", "requestId": 78,
            })
            try:
                connection.request(
                    "POST", "/api/analyze", payload,
                    {"Content-Type": "application/json", "Connection": "close"}
                )
                response = connection.getresponse()
                active_result.append((response.status, response.read()))
            except Exception as exc:
                active_result.append(exc)
            finally:
                connection.close()

        active_thread = threading.Thread(target=post_active_search, daemon=True)
        partial_socket = None
        try:
            self.wait_until(self.get_health)
            active_thread.start()
            self.wait_until(lambda: self.pid_path.exists())
            self.wait_until(
                lambda: self.log_path.exists()
                and "CMD:go " in self.log_path.read_text(encoding="utf-8")
            )

            body = (
                b'{"fen":"rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",'
                b'"from":"e2"}'
            )
            partial_socket = socket.create_connection(
                ("127.0.0.1", self.port), timeout=3
            )
            partial_socket.settimeout(5)
            partial_socket.sendall((
                "POST /api/legal HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{self.port}\r\n"
                "Content-Type: application/json\r\n"
                f"Content-Length: {len(body)}\r\n"
                "Connection: close\r\n\r\n"
            ).encode("ascii") + body[:8])
            self.wait_until(lambda: Path(self.env["PCHESS_SIGTERM_BODY_READ"]).exists())

            self.server.send_signal(signal.SIGTERM)
            self.wait_until(lambda: Path(self.env["PCHESS_SIGTERM_CLOSING"]).exists())
            partial_socket.sendall(body[8:])

            response = http.client.HTTPResponse(partial_socket)
            response.begin()
            partial_payload = response.read()
            self.assertEqual(response.status, 503, partial_payload)
            self.assertEqual(
                json.loads(partial_payload),
                {"error": "Server is shutting down"},
            )

            self.server.wait(timeout=8)
            active_thread.join(timeout=5)
            self.assertEqual(self.server.returncode, 0)
            self.assertFalse(active_thread.is_alive())
            self.assertTrue(active_result, "active search handler did not finish")
            if isinstance(active_result[0], tuple):
                self.assertIn(active_result[0][0], (200, 409))

            self.assertTrue(self.record_path.exists())
            record = json.loads(self.record_path.read_text(encoding="utf-8"))
            self.assertTrue(record["session_was_present"], record)
            self.assertIsNotNone(record["process_returncode"], record)
            self.assertTrue(record["stdin_closed"], record)
            self.assertTrue(record["stdout_closed"], record)
            self.assertFalse(record["reader_alive"], record)
            self.assertEqual(record["live_uci_reader_threads"], [], record)
            uci_pid = int(self.pid_path.read_text(encoding="ascii"))
            with self.assertRaises(ProcessLookupError):
                os.kill(uci_pid, 0)
        finally:
            if partial_socket is not None:
                partial_socket.close()
            if self.server.poll() is None:
                self.server.kill()
                self.server.wait(timeout=3)
            active_thread.join(timeout=2)

if __name__ == "__main__":
    unittest.main()
