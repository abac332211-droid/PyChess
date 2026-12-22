import http.client
import socket
import threading
import unittest
from unittest.mock import patch

from educational_arrows import server as app
from educational_arrows.server import EngineBridge, EngineShuttingDownError


class _ExitedProcess:
    stdin = None
    stdout = None
    stderr = None

    def __init__(self):
        self.returncode = None

    def poll(self):
        return self.returncode

    def terminate(self):
        self.returncode = 0

    def kill(self):
        self.returncode = 0

    def wait(self, timeout=None):
        self.returncode = 0
        return 0


class TestShutdownRegressions(unittest.TestCase):
    def test_state_lock_remains_available_while_popen_is_blocked_and_shutdown_wins(self):
        bridge = EngineBridge()
        popen_entered = threading.Event()
        release_popen = threading.Event()
        process = _ExitedProcess()
        errors = []

        def blocked_popen(*args, **kwargs):
            popen_entered.set()
            if not release_popen.wait(2):
                raise AssertionError("test did not release Popen")
            return process

        with patch("educational_arrows.server.subprocess.Popen", side_effect=blocked_popen):
            worker = threading.Thread(
                target=lambda: self._capture(bridge._ensure_started, errors),
                daemon=True,
            )
            worker.start()
            self.assertTrue(popen_entered.wait(1), "Popen was not entered")

            # This is the key invariant: state_lock must not be held by Popen.
            acquired = bridge.state_lock.acquire(timeout=0.5)
            self.assertTrue(acquired, "state_lock was held throughout Popen")
            try:
                bridge.shutting_down = True
                bridge.generation += 1
            finally:
                bridge.state_lock.release()

            release_popen.set()
            worker.join(timeout=2)
            self.assertFalse(worker.is_alive())
            self.assertEqual(len(errors), 1)
            self.assertIsInstance(errors[0], EngineShuttingDownError)
            self.assertIs(bridge.session["process"], process)

        bridge.close()
        self.assertIsNone(bridge.session)
        self.assertEqual(process.poll(), 0)

    @staticmethod
    def _capture(call, errors):
        try:
            call()
        except Exception as exc:
            errors.append(exc)

    def test_search_waiting_for_search_lock_cannot_spawn_after_shutdown(self):
        bridge = EngineBridge()
        entered_wait = threading.Event()
        underlying = threading.Lock()

        class ObservableLock:
            def __enter__(self):
                entered_wait.set()
                underlying.acquire()
                return self

            def __exit__(self, exc_type, exc, tb):
                underlying.release()

        bridge.search_lock = ObservableLock()
        underlying.acquire()
        token = bridge._begin_request()
        results = []
        with patch("educational_arrows.server.subprocess.Popen") as popen:
            worker = threading.Thread(
                target=lambda: results.append(bridge._run_search(
                    app.START_FEN, 1, None, 1, token
                )),
                daemon=True,
            )
            worker.start()
            self.assertTrue(entered_wait.wait(1), "search did not queue on search_lock")
            with bridge.state_lock:
                bridge.shutting_down = True
                bridge.generation += 1
            underlying.release()
            worker.join(timeout=2)
            self.assertFalse(worker.is_alive())
            popen.assert_not_called()
            self.assertEqual(results[0][2], "0000")
        bridge.close()

    def test_http_body_completed_after_shutdown_returns_503_without_dispatch(self):
        read_started = threading.Event()
        release_read = threading.Event()

        class BlockingReader:
            def __init__(self, stream):
                self.stream = stream

            def read(self, size=-1):
                read_started.set()
                if not release_read.wait(2):
                    raise socket.timeout()
                return self.stream.read(size)

            def __getattr__(self, name):
                return getattr(self.stream, name)

        class BlockingBodyHandler(app.Handler):
            def setup(self):
                super().setup()
                self.rfile = BlockingReader(self.rfile)

        httpd = app.BoundedThreadingHTTPServer(
            ("127.0.0.1", 0), BlockingBodyHandler
        )
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        connection = None
        old_shutdown = app.ENGINE.shutting_down
        body = b'{"fen":"' + app.START_FEN.encode("ascii") + b'","from":"e2"}'
        try:
            connection = socket.create_connection(
                ("127.0.0.1", httpd.server_address[1]), timeout=3
            )
            connection.settimeout(3)
            header = (
                f"POST /api/legal HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{httpd.server_address[1]}\r\n"
                "Content-Type: application/json\r\n"
                f"Content-Length: {len(body)}\r\n"
                "Connection: close\r\n\r\n"
            ).encode("ascii")
            connection.sendall(header + body[:5])
            self.assertTrue(read_started.wait(1), "handler did not begin body read")
            with app.ENGINE.state_lock:
                app.ENGINE.shutting_down = True
            connection.sendall(body[5:])
            release_read.set()
            response = http.client.HTTPResponse(connection)
            response.begin()
            payload = response.read()
            self.assertEqual(response.status, 503, payload)
            self.assertEqual(payload, b'{"error": "Server is shutting down"}')
        finally:
            release_read.set()
            with app.ENGINE.state_lock:
                app.ENGINE.shutting_down = old_shutdown
            if connection is not None:
                connection.close()
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)
            self.assertFalse(thread.is_alive())


    def test_get_after_shutdown_returns_503(self):
        old_shutdown = app.ENGINE.shutting_down
        httpd = app.BoundedThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        connection = None
        try:
            with app.ENGINE.state_lock:
                app.ENGINE.shutting_down = True
            connection = http.client.HTTPConnection(
                "127.0.0.1", httpd.server_address[1], timeout=3
            )
            connection.request("GET", "/api/health", headers={"Connection": "close"})
            response = connection.getresponse()
            payload = response.read()
            self.assertEqual(response.status, 503, payload)
            self.assertEqual(payload, b'{"error": "Server is shutting down"}')
        finally:
            with app.ENGINE.state_lock:
                app.ENGINE.shutting_down = old_shutdown
            if connection is not None:
                connection.close()
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)
            self.assertFalse(thread.is_alive())

if __name__ == "__main__":
    unittest.main()
