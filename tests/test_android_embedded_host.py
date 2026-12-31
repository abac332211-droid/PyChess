import http.client
import json
import queue
import subprocess
import tempfile
import threading
import time
import unittest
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

    def test_stop_closes_engine_before_draining_active_http_handlers(self):
        android_host.stop()
        request_entered = threading.Event()
        release_after_engine_close = threading.Event()
        allow_handler_finish = threading.Event()
        handler_unblocked = threading.Event()
        engine_close_entered = threading.Event()
        server_close_entered = threading.Event()
        server_close_returned = threading.Event()
        stop_returned = threading.Event()
        request_results = []
        stop_errors = []
        event_order = []

        class BlockingHandler(app.BaseHTTPRequestHandler):
            def do_GET(self):
                event_order.append("handler-start")
                request_entered.set()
                if not release_after_engine_close.wait(5):
                    self.send_error(504, "engine close did not release the active request")
                    return
                handler_unblocked.set()
                if not allow_handler_finish.wait(5):
                    self.send_error(504, "test request completion gate timed out")
                    return
                event_order.append("handler-end")
                body = b"request-complete"
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, _fmt, *_args):
                pass

        def close_engine():
            # Simulate EngineBridge.close() releasing an in-flight UCI request.
            event_order.append("engine-close")
            engine_close_entered.set()
            release_after_engine_close.set()

        def stop_host():
            try:
                android_host.stop()
            except Exception as exc:
                stop_errors.append(exc)
            finally:
                stop_returned.set()

        original_server_close = app.BoundedThreadingHTTPServer.server_close

        def watched_server_close(server):
            event_order.append("server-close-enter")
            server_close_entered.set()
            try:
                return original_server_close(server)
            finally:
                event_order.append("server-close-return")
                server_close_returned.set()

        with tempfile.TemporaryDirectory(prefix="pychess-http-drain-") as tmp:
            Path(tmp, "index.html").write_text("<!doctype html>", encoding="utf-8")
            with patch.object(
                android_host, "_ensure_started_in_process", new=lambda _self: None
            ), patch.object(app, "Handler", BlockingHandler), patch.object(
                app.ENGINE, "close", side_effect=close_engine
            ), patch.object(
                app.BoundedThreadingHTTPServer, "server_close", new=watched_server_close
            ):
                try:
                    url = android_host.start(tmp, 0, TEST_SESSION_TOKEN)
                    port = int(url.rsplit(":", 1)[1].rstrip("/"))

                    def make_request():
                        connection = http.client.HTTPConnection(
                            "127.0.0.1", port, timeout=5
                        )
                        try:
                            connection.request("GET", "/")
                            response = connection.getresponse()
                            request_results.append((response.status, response.read()))
                        except Exception as exc:
                            request_results.append(exc)
                        finally:
                            connection.close()

                    requester = threading.Thread(target=make_request, daemon=True)
                    requester.start()
                    self.assertTrue(
                        request_entered.wait(2),
                        "The HTTP request handler did not enter its blocking section",
                    )

                    stopper = threading.Thread(target=stop_host, daemon=True)
                    stopper.start()
                    self.assertTrue(
                        engine_close_entered.wait(2),
                        "EngineBridge.close was not called before the HTTP handler drained",
                    )
                    self.assertTrue(
                        handler_unblocked.wait(2),
                        "Engine close did not unblock the active HTTP handler",
                    )
                    self.assertTrue(
                        server_close_entered.wait(2),
                        "server_close was not reached after engine shutdown",
                    )
                    self.assertFalse(
                        server_close_returned.wait(0.2),
                        "server_close returned while an accepted HTTP handler was still active",
                    )
                    self.assertFalse(
                        stop_returned.is_set(),
                        "Host shutdown returned before the accepted HTTP handler drained",
                    )
                    self.assertTrue(requester.is_alive())
                    allow_handler_finish.set()

                    requester.join(timeout=3)
                    stopper.join(timeout=3)
                    self.assertFalse(requester.is_alive(), "HTTP request did not finish")
                    self.assertFalse(stopper.is_alive(), "Host shutdown did not finish")
                    self.assertTrue(server_close_returned.is_set())
                    self.assertTrue(stop_returned.is_set())
                    self.assertFalse(stop_errors, stop_errors)
                    self.assertLess(
                        event_order.index("engine-close"),
                        event_order.index("server-close-enter"),
                    )
                    self.assertLess(
                        event_order.index("server-close-enter"),
                        event_order.index("handler-end"),
                    )
                    self.assertLess(
                        event_order.index("handler-end"),
                        event_order.index("server-close-return"),
                    )
                    self.assertEqual(request_results, [(200, b"request-complete")])
                    self.assertIsNone(android_host._HTTPD)
                    self.assertIsNone(android_host._HTTP_THREAD)
                finally:
                    allow_handler_finish.set()
                    release_after_engine_close.set()
                    if android_host._HTTPD is not None:
                        android_host.stop()

    def test_start_rejects_out_of_range_ports(self):
        for port in (-1, 65536):
            with self.subTest(port=port):
                with self.assertRaises(ValueError):
                    android_host.start(
                        "/does/not/need/to/exist",
                        port,
                        TEST_SESSION_TOKEN,
                    )

    def test_http_thread_start_failure_closes_socket_and_restores_host_globals(self):
        android_host.stop()
        previous_ensure_started = app.EngineBridge._ensure_started
        previous_timeout = app.ENGINE.HANDSHAKE_TIMEOUT
        previous_web_root = app.WEB_ROOT
        cleanup_calls = []

        class FakeHTTPServer:
            def __init__(self, _address, _handler):
                self.server_address = ("127.0.0.1", 19003)
                self.session_token = TEST_SESSION_TOKEN
                self.closed = False

            def serve_forever(self):
                raise AssertionError("HTTP server thread must not run in this failure test")

            def server_close(self):
                self.closed = True
                cleanup_calls.append("socket")

        fake_server = None

        def make_server(address, handler):
            nonlocal fake_server
            fake_server = FakeHTTPServer(address, handler)
            return fake_server

        with tempfile.TemporaryDirectory(prefix="pychess-host-thread-start-") as tmp:
            Path(tmp, "index.html").write_text("<!doctype html>", encoding="utf-8")
            with patch.object(
                android_host,
                "_ensure_started_in_process",
                new=lambda _self: None,
            ):
                with patch.object(
                    app, "BoundedThreadingHTTPServer", side_effect=make_server
                ):
                    with patch.object(
                        threading.Thread,
                        "start",
                        side_effect=RuntimeError("thread start denied"),
                    ):
                        with patch.object(
                            app.ENGINE,
                            "close",
                            side_effect=lambda: cleanup_calls.append("engine"),
                        ):
                            with self.assertRaisesRegex(RuntimeError, "thread start denied"):
                                android_host.start(tmp, 0, TEST_SESSION_TOKEN)

        self.assertIsNotNone(fake_server)
        self.assertTrue(fake_server.closed)
        self.assertEqual(cleanup_calls, ["socket", "engine"])
        self.assertIsNone(android_host._HTTPD)
        self.assertIsNone(android_host._HTTP_THREAD)
        self.assertIsNone(android_host._PREVIOUS_HANDSHAKE_TIMEOUT)
        self.assertIsNone(android_host._PREVIOUS_WEB_ROOT)
        self.assertIs(app.EngineBridge._ensure_started, previous_ensure_started)
        self.assertEqual(app.ENGINE.HANDSHAKE_TIMEOUT, previous_timeout)
        self.assertIs(app.WEB_ROOT, previous_web_root)

    def test_start_rejects_a_different_asset_root_for_the_active_session(self):
        android_host.stop()

        class FakeHTTPServer:
            def __init__(self, address, _handler):
                self.server_address = (address[0], 19002)
                self._stopped = threading.Event()

            def serve_forever(self):
                self._stopped.wait()

            def shutdown(self):
                self._stopped.set()

            def server_close(self):
                self._stopped.set()

        with tempfile.TemporaryDirectory(prefix="pychess-host-assets-a-") as first, \
             tempfile.TemporaryDirectory(prefix="pychess-host-assets-b-") as second:
            Path(first, "index.html").write_text("<!doctype html><title>A</title>", encoding="utf-8")
            Path(second, "index.html").write_text("<!doctype html><title>B</title>", encoding="utf-8")

            with patch.object(android_host, "_ensure_started_in_process", new=lambda _self: None), \
                 patch.object(app, "BoundedThreadingHTTPServer", FakeHTTPServer):
                try:
                    first_url = android_host.start(first, 0, TEST_SESSION_TOKEN)
                    self.assertEqual(first_url, "http://127.0.0.1:19002/")
                    self.assertEqual(android_host._HTTPD.web_root, Path(first).resolve())
                    self.assertEqual(app.WEB_ROOT, Path(first).resolve())
                    self.assertEqual(
                        android_host.start(first, 0, TEST_SESSION_TOKEN),
                        first_url,
                        "A same-session start with port=0 must reuse its assigned endpoint",
                    )

                    with self.assertRaisesRegex(RuntimeError, "different web asset version"):
                        android_host.start(second, 0, TEST_SESSION_TOKEN)

                    # A rejected second Activity must not retarget the live
                    # handler's global web root or replace its active listener.
                    self.assertEqual(android_host._HTTPD.web_root, Path(first).resolve())
                    self.assertEqual(app.WEB_ROOT, Path(first).resolve())
                    self.assertEqual(android_host._HTTPD.server_address[1], 19002)
                finally:
                    if android_host._HTTPD is not None:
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

    def test_stop_fails_closed_and_restart_waits_for_old_worker_after_close_failure(self):
        android_host.stop()
        search_entered = threading.Event()
        release_worker = threading.Event()
        previous_ensure_started = app.EngineBridge._ensure_started
        previous_handshake_timeout = app.ENGINE.HANDSHAKE_TIMEOUT
        previous_web_root = app.WEB_ROOT
        old_session = None
        old_process = None
        old_worker = None
        old_httpd = None
        old_http_thread = None

        def noncooperative_search(_searcher, **_kwargs):
            search_entered.set()
            release_worker.wait()
            return None, []

        try:
            with tempfile.TemporaryDirectory(prefix="pychess-stop-restart-") as tmp:
                Path(tmp, "index.html").write_text(
                    "<!doctype html><title>PyChess</title>", encoding="utf-8"
                )

                with patch.object(
                    uci_module.Searcher,
                    "search_with_pv",
                    new=noncooperative_search,
                ), patch.object(uci_module, "UCI_STOP_TIMEOUT_SECONDS", 0.05):
                    first_url = android_host.start(tmp, 0, TEST_SESSION_TOKEN)
                    old_httpd = android_host._HTTPD
                    old_http_thread = android_host._HTTP_THREAD
                    old_session = app.ENGINE.session
                    self.assertIsNotNone(old_session)
                    old_process = old_session["process"]
                    self.assertTrue(old_session["ready"])
                    self.assertIsNone(old_process.poll())

                    first_port = int(first_url.rsplit(":", 1)[1].rstrip("/"))
                    connection = http.client.HTTPConnection(
                        "127.0.0.1", first_port, timeout=2
                    )
                    try:
                        connection.request(
                            "GET",
                            "/api/health",
                            headers={"X-PyChess-Token": TEST_SESSION_TOKEN},
                        )
                        response = connection.getresponse()
                        response.read()
                        self.assertEqual(response.status, 200)
                    finally:
                        connection.close()

                    app.ENGINE._write("position startpos", old_session)
                    app.ENGINE._write("go depth 1", old_session)
                    self.assertTrue(
                        search_entered.wait(2),
                        "The deliberately blocked Android UCI search did not start",
                    )
                    with old_process._engine.lock:
                        searcher = old_process._engine.active_searcher
                        self.assertIsNotNone(searcher)
                        old_worker = searcher.thread
                    self.assertTrue(old_worker.is_alive())

                    # The actual EngineBridge.close() must fail while the
                    # in-process search worker cannot be joined. stop() must
                    # nevertheless tear down HTTP and restore host globals.
                    with self.assertRaises(app.ProcessTerminationError):
                        android_host.stop()

                    self.assertTrue(old_worker.is_alive())
                    self.assertIs(app.ENGINE.session, old_session)
                    self.assertFalse(old_session["ready"])
                    self.assertIsNone(android_host._HTTPD)
                    self.assertIsNone(android_host._HTTP_THREAD)
                    self.assertIsNone(old_httpd.session_token)
                    self.assertTrue(old_httpd.require_session_token)
                    self.assertFalse(
                        old_http_thread.is_alive(),
                        "HTTP serving thread remained alive after stop() failed",
                    )
                    self.assertIs(
                        app.EngineBridge._ensure_started,
                        android_host._ORIGINAL_ENSURE_STARTED,
                    )
                    self.assertEqual(
                        app.ENGINE.HANDSHAKE_TIMEOUT, previous_handshake_timeout
                    )
                    self.assertEqual(app.WEB_ROOT, previous_web_root)

                    # The listener is closed as part of stop(), not left
                    # reachable with an invalidated session token.
                    closed_connection = http.client.HTTPConnection(
                        "127.0.0.1", first_port, timeout=1
                    )
                    try:
                        with self.assertRaises(OSError):
                            closed_connection.request("GET", "/api/health")
                    finally:
                        closed_connection.close()

                    session_counter_before_retry = app.ENGINE._session_counter
                    with self.assertRaises(app.ProcessTerminationError):
                        android_host.start(tmp, 0, "B" * 43)
                    self.assertIs(app.ENGINE.session, old_session)
                    self.assertIs(app.ENGINE.process, old_process)
                    self.assertEqual(
                        app.ENGINE._session_counter, session_counter_before_retry
                    )
                    self.assertIsNone(old_process.poll())
                    self.assertTrue(old_worker.is_alive())
                    self.assertIsNone(android_host._HTTPD)
                    self.assertIsNone(android_host._HTTP_THREAD)
                    self.assertEqual(
                        app.ENGINE.HANDSHAKE_TIMEOUT, previous_handshake_timeout
                    )
                    self.assertEqual(app.WEB_ROOT, previous_web_root)

                    # A restart becomes legal only after the old worker and
                    # its in-process UCI adapter have both actually exited.
                    release_worker.set()
                    old_worker.join(timeout=5)
                    self.assertFalse(old_worker.is_alive())
                    old_process.wait(timeout=5)
                    self.assertIsNotNone(old_process.poll())
                    self.assertFalse(old_process._thread.is_alive())

                    second_url = android_host.start(tmp, 0, "B" * 43)
                    new_session = app.ENGINE.session
                    self.assertIsNotNone(new_session)
                    self.assertIsNot(new_session, old_session)
                    self.assertIsNot(new_session["process"], old_process)
                    self.assertEqual(
                        app.ENGINE._session_counter,
                        session_counter_before_retry + 1,
                    )
                    self.assertTrue(new_session["ready"])
                    self.assertIsNone(new_session["process"].poll())
                    self.assertEqual(android_host._HTTPD.session_token, "B" * 43)
                    self.assertTrue(second_url.startswith("http://127.0.0.1:"))

                    android_host.stop()
                    self.assertIsNone(android_host._HTTPD)
                    self.assertIsNone(android_host._HTTP_THREAD)
                    self.assertIs(
                        app.EngineBridge._ensure_started,
                        android_host._ORIGINAL_ENSURE_STARTED,
                    )
                    self.assertEqual(
                        app.ENGINE.HANDSHAKE_TIMEOUT, previous_handshake_timeout
                    )
                    self.assertEqual(app.WEB_ROOT, previous_web_root)
        finally:
            release_worker.set()
            if old_worker is not None:
                old_worker.join(timeout=5)
            if old_process is not None:
                try:
                    old_process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
            android_host.stop()
            app.EngineBridge._ensure_started = previous_ensure_started
            app.ENGINE.HANDSHAKE_TIMEOUT = previous_handshake_timeout
            app.WEB_ROOT = previous_web_root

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


if __name__ == "__main__":
    unittest.main()
