import http.client
import json
import queue
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock
from pathlib import Path
from unittest.mock import patch

from pychess_engine import uci as uci_module
from educational_arrows import android_host
from educational_arrows import server as app
from educational_arrows.android_host import _InProcessUCIProcess, _OUTPUT_END, _QueueReader


TEST_SESSION_TOKEN = "A" * 43


class TestAndroidEmbeddedHost(unittest.TestCase):
    def test_start_rejects_missing_or_malformed_session_token(self):
        for token in (None, "", "short", "A" * 42, "A" * 44, "A" * 42 + "!"):
            with self.subTest(token=token):
                with self.assertRaises(ValueError):
                    android_host.start("/does/not/need/to/exist", 0, token)

    def test_start_waits_until_concurrent_stop_finishes_engine_teardown(self):
        android_host.stop()
        close_entered = threading.Event()
        release_close = threading.Event()
        start_attempted = threading.Event()
        start_returned = threading.Event()
        start_result = []
        stop_errors = []
        start_errors = []

        class FakeHTTPServer:
            def __init__(self, address, _handler):
                self.server_address = (address[0], 19001)
                self._stopped = threading.Event()

            def serve_forever(self):
                self._stopped.wait()

            def shutdown(self):
                self._stopped.set()

            def server_close(self):
                self._stopped.set()

        def blocked_engine_close():
            close_entered.set()
            if not release_close.wait(3):
                raise TimeoutError("test did not release EngineBridge.close")

        with tempfile.TemporaryDirectory(prefix="pychess-host-race-") as tmp:
            Path(tmp, "index.html").write_text("<!doctype html>", encoding="utf-8")

            def stop_host():
                try:
                    android_host.stop()
                except Exception as exc:
                    stop_errors.append(exc)

            def start_host():
                start_attempted.set()
                try:
                    start_result.append(android_host.start(tmp, 0, TEST_SESSION_TOKEN))
                except Exception as exc:
                    start_errors.append(exc)
                finally:
                    start_returned.set()

            with patch.object(app.ENGINE, "close", side_effect=blocked_engine_close), \
                 patch.object(android_host, "_ensure_started_in_process", new=lambda _self: None), \
                 patch.object(app, "BoundedThreadingHTTPServer", FakeHTTPServer):
                stopper = threading.Thread(target=stop_host, daemon=True)
                starter = None
                stopper.start()
                try:
                    self.assertTrue(close_entered.wait(2), "stop did not reach EngineBridge.close")
                    starter = threading.Thread(target=start_host, daemon=True)
                    starter.start()
                    self.assertTrue(start_attempted.wait(1), "start thread was not scheduled")
                    self.assertFalse(
                        start_returned.wait(0.1),
                        "start raced ahead before the previous engine teardown completed",
                    )
                finally:
                    release_close.set()
                    stopper.join(timeout=3)
                    if starter is not None:
                        starter.join(timeout=3)

                self.assertFalse(stopper.is_alive(), "stop thread did not finish")
                self.assertFalse(starter.is_alive(), "start thread did not finish")
                self.assertFalse(stop_errors, stop_errors)
                self.assertFalse(start_errors, start_errors)
                self.assertTrue(start_returned.is_set())
                self.assertEqual(start_result, ["http://127.0.0.1:19001/"])
                with self.assertRaisesRegex(RuntimeError, "different session"):
                    android_host.start(tmp, 0, "B" * 43)
                android_host.stop()

    def test_queue_reader_close_unblocks_a_waiting_consumer(self):
        reader = _QueueReader(queue.Queue(), _OUTPUT_END)
        finished = threading.Event()
        outcomes = []

        def consume():
            try:
                next(reader)
            except StopIteration:
                outcomes.append("closed")
            finally:
                finished.set()

        worker = threading.Thread(target=consume, daemon=True)
        worker.start()
        reader.close()
        self.assertTrue(finished.wait(2), "close must unblock Queue.get()")
        worker.join(timeout=2)
        self.assertEqual(outcomes, ["closed"])

    def test_embedded_process_kill_stops_an_active_search_before_quit(self):
        process = _InProcessUCIProcess()
        process.stdin.write("uci\nisready\nposition startpos\ngo infinite\n")
        process.stdin.flush()

        saw_search_info = False
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                item = process._output_items.get(timeout=0.25)
            except queue.Empty:
                continue
            if item is _OUTPUT_END:
                break
            if isinstance(item, str) and item.startswith("info depth "):
                saw_search_info = True
                break

        self.assertTrue(saw_search_info, "The embedded UCI engine did not start searching")
        # Android embeds UCI in a Python thread, not a killable OS process.
        # kill() must not claim success if the cooperative stop has not exited.
        try:
            process.kill()
        except OSError:
            pass
        self.assertEqual(process.wait(timeout=10), 0)

    def test_unresponsive_uci_loop_is_not_misreported_as_killed_or_replaced(self):
        search_entered = threading.Event()
        release_worker = threading.Event()
        bridge = app.EngineBridge()
        bridge.HANDSHAKE_TIMEOUT = 2.0
        session = None
        process = None

        def uncooperative_uci_loop(input_stream, output_stream, error_stream, engine=None):
            for raw in input_stream:
                command = raw.strip()
                if command == "uci":
                    output_stream.write("id name UncooperativeTestEngine\nuciok\n")
                elif command == "isready":
                    output_stream.write("readyok\n")
                elif command.startswith("go "):
                    search_entered.set()
                    release_worker.wait()
                    output_stream.write("bestmove 0000\n")
                elif command == "quit":
                    return

        try:
            with patch.object(
                app.EngineBridge, "_ensure_started", android_host._ensure_started_in_process
            ), patch.object(uci_module, "uci_loop", side_effect=uncooperative_uci_loop):
                session = bridge._ensure_started()
                process = session["process"]
                bridge._write("go infinite", session)
                self.assertTrue(search_entered.wait(2), "The fake UCI loop did not enter search")

                with self.assertRaises(app.ProcessTerminationError):
                    bridge._shutdown_session(session)

                self.assertIs(bridge.session, session)
                self.assertFalse(session["ready"])
                self.assertEqual(bridge._session_counter, 1)

                # A second start must not overlap the still-running UCI thread.
                with patch.object(
                    bridge, "_shutdown_session",
                    side_effect=app.ProcessTerminationError("worker is still alive"),
                ):
                    with self.assertRaises(app.ProcessTerminationError):
                        bridge._ensure_started()
                self.assertEqual(bridge._session_counter, 1)
        finally:
            release_worker.set()
            if process is not None:
                self.assertEqual(process.wait(timeout=3), 0)
                bridge._shutdown_session(session)

    def test_noncooperative_search_worker_keeps_android_session_alive_after_uci_loop_exits(self):
        search_entered = threading.Event()
        release_worker = threading.Event()
        uci_loop_exited = threading.Event()
        original_uci_loop = uci_module.uci_loop
        bridge = app.EngineBridge()
        bridge.HANDSHAKE_TIMEOUT = 2.0
        session = None
        process = None

        def noncooperative_search(_searcher, **_kwargs):
            # Model a Python search routine that does not observe request_stop().
            search_entered.set()
            release_worker.wait()
            return None, []

        def observe_uci_loop(*args, **kwargs):
            try:
                return original_uci_loop(*args, **kwargs)
            finally:
                uci_loop_exited.set()

        try:
            with patch.object(
                app.EngineBridge, "_ensure_started", android_host._ensure_started_in_process
            ), patch.object(
                uci_module.Searcher, "search_with_pv", new=noncooperative_search
            ), patch.object(
                uci_module, "uci_loop", side_effect=observe_uci_loop
            ), patch.object(
                uci_module, "UCI_STOP_TIMEOUT_SECONDS", 0.05
            ):
                session = bridge._ensure_started()
                process = session["process"]
                bridge._write("setoption name OwnBook value false", session)
                bridge._write("position startpos", session)
                bridge._write("go depth 1", session)
                self.assertTrue(
                    search_entered.wait(2),
                    "The nested Searcher thread did not enter its non-cooperative search",
                )

                # stop makes the UCI command loop hit its bounded worker-join
                # timeout and return, while the nested Searcher thread is still
                # blocked. The adapter must remain alive until that thread ends.
                bridge._write("stop", session)
                self.assertTrue(
                    uci_loop_exited.wait(2),
                    "The UCI command loop did not exit after its bounded stop timeout",
                )
                self.assertTrue(process._thread.is_alive())
                self.assertIsNone(
                    process.poll(),
                    "The in-process adapter reported exit while its Searcher thread was alive",
                )
                with self.assertRaises(app.ProcessTerminationError):
                    bridge._shutdown_session(session)

                self.assertIs(bridge.session, session)
                self.assertIs(bridge.process, process)
                self.assertFalse(session["ready"])
                self.assertEqual(bridge._session_counter, 1)

                # A later start must still refuse a replacement while the
                # actual nested search thread, not just the command loop, lives.
                with patch.object(
                    bridge, "_shutdown_session",
                    side_effect=app.ProcessTerminationError("nested worker is still alive"),
                ):
                    with self.assertRaises(app.ProcessTerminationError):
                        bridge._ensure_started()
                self.assertEqual(bridge._session_counter, 1)
        finally:
            release_worker.set()
            if process is not None:
                self.assertEqual(process.wait(timeout=3), 0)
            if session is not None and bridge.session is session:
                bridge._shutdown_session(session)

    def test_embedded_server_and_uci_engine(self):
        web_root = Path(__file__).resolve().parents[1] / "web"
        previous_handshake_timeout = app.ENGINE.HANDSHAKE_TIMEOUT
        base_url = android_host.start(str(web_root), 0, TEST_SESSION_TOKEN)
        session = app.ENGINE.session
        self.assertIsNotNone(session, "Android host startup must prepare the embedded UCI engine")
        self.assertTrue(session["ready"], "Android host must not report ready before UCI handshake")
        self.assertIsNone(session["process"].poll(), "Prepared UCI session must still be alive")
        self.assertIsInstance(android_host._HTTPD, app.BoundedThreadingHTTPServer)
        port = int(base_url.rsplit(":", 1)[1].rstrip("/"))
        try:
            self.assertTrue(android_host._HTTPD.require_session_token)
            self.assertEqual(android_host._HTTPD.session_token, TEST_SESSION_TOKEN)

            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
            connection.request("GET", "/api/health")
            unauthorized = connection.getresponse()
            unauthorized_body = unauthorized.read()
            connection.close()
            self.assertEqual(unauthorized.status, 403, unauthorized_body.decode("utf-8"))

            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
            connection.request(
                "GET", "/api/health",
                headers={"X-PyChess-Token": "B" * 43},
            )
            wrong = connection.getresponse()
            wrong_body = wrong.read()
            connection.close()
            self.assertEqual(wrong.status, 403, wrong_body.decode("utf-8"))

            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
            connection.request(
                "GET", "/api/health",
                headers={"X-PyChess-Token": TEST_SESSION_TOKEN},
            )
            health_response = connection.getresponse()
            health = json.loads(health_response.read())
            connection.close()
            self.assertEqual(health_response.status, 200)
            self.assertTrue(health["ok"])

            payload = json.dumps({
                "fen": app.START_FEN,
                "history": [],
                "from": "e2",
                "depth": 1,
                "clientId": "android-embedded-test",
                "requestId": 1,
            })
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
            connection.request(
                "POST",
                "/api/analyze",
                body=payload,
                headers={
                    "Content-Type": "application/json",
                    "X-PyChess-Token": TEST_SESSION_TOKEN,
                },
            )
            response = connection.getresponse()
            result = json.loads(response.read())
            connection.close()

            self.assertEqual(response.status, 200, result)
            self.assertTrue(result["complete"])
            self.assertEqual(result["legalMoveCount"], 2)
            self.assertGreaterEqual(len(result["moves"]), 1)
            self.assertTrue(all(item.get("uci") for item in result["moves"]))
        finally:
            android_host.stop()
            self.assertEqual(
                app.ENGINE.HANDSHAKE_TIMEOUT, previous_handshake_timeout
            )


    def test_stop_keeps_in_process_adapter_and_clears_httpd_on_engine_close_failure(self):
        original_ensure = app.EngineBridge._ensure_started
        original_timeout = app.ENGINE.HANDSHAKE_TIMEOUT
        original_httpd = android_host._HTTPD
        original_thread = android_host._HTTP_THREAD
        original_prev_timeout = android_host._PREVIOUS_HANDSHAKE_TIMEOUT
        fake_httpd = mock.MagicMock()
        app.EngineBridge._ensure_started = android_host._ensure_started_in_process
        android_host._HTTPD = fake_httpd
        android_host._HTTP_THREAD = None
        android_host._PREVIOUS_HANDSHAKE_TIMEOUT = 10.0
        try:
            with mock.patch.object(
                app.ENGINE,
                "close",
                side_effect=app.ProcessTerminationError("stuck worker"),
            ):
                with self.assertRaises(app.ProcessTerminationError):
                    android_host.stop()
            fake_httpd.shutdown.assert_called_once()
            fake_httpd.server_close.assert_called_once()
            self.assertIsNone(android_host._HTTPD)
            self.assertIsNone(android_host._HTTP_THREAD)
            self.assertIs(
                app.EngineBridge._ensure_started,
                android_host._ensure_started_in_process,
            )
            self.assertEqual(android_host._PREVIOUS_HANDSHAKE_TIMEOUT, 10.0)
        finally:
            app.EngineBridge._ensure_started = original_ensure
            app.ENGINE.HANDSHAKE_TIMEOUT = original_timeout
            android_host._HTTPD = original_httpd
            android_host._HTTP_THREAD = original_thread
            android_host._PREVIOUS_HANDSHAKE_TIMEOUT = original_prev_timeout



if __name__ == "__main__":
    unittest.main()
