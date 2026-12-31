"""Android host adapter: run the existing UCI loop inside Chaquopy.

Desktop builds continue to use EngineBridge's normal child process. Android uses
this adapter because an embedded Python runtime cannot start a second CPython
executable with subprocess.Popen.
"""
from __future__ import annotations

import hmac
import os
import queue
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import server as app


_INPUT_END = object()
_OUTPUT_END = object()
_SERVER_LOCK = threading.Lock()
_HTTPD = None
_HTTP_THREAD = None
_ORIGINAL_ENSURE_STARTED = app.EngineBridge._ensure_started
_PREVIOUS_HANDSHAKE_TIMEOUT = None
_PREVIOUS_WEB_ROOT = None
_ANDROID_HANDSHAKE_TIMEOUT = 60.0
_SESSION_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{43}$")


def _validate_session_token(session_token: str) -> str:
    if not isinstance(session_token, str) or _SESSION_TOKEN_PATTERN.fullmatch(session_token) is None:
        raise ValueError("Android host requires a 256-bit URL-safe session token")
    return session_token


class _QueueReader:
    def __init__(self, items: queue.Queue, sentinel: object):
        self._items = items
        self._sentinel = sentinel
        self._close_lock = threading.Lock()
        self._closed = False

    def __iter__(self):
        return self

    def __next__(self):
        item = self._items.get()
        if item is self._sentinel:
            raise StopIteration
        return item

    def close(self):
        # Unblock a pump waiting in Queue.get(). The writer may also enqueue
        # its own sentinel when it exits; duplicate sentinels are harmless.
        with self._close_lock:
            if self._closed:
                return
            self._closed = True
            self._items.put(self._sentinel)


class _QueueWriter:
    def __init__(self, items: queue.Queue, sentinel: object):
        self._items = items
        self._sentinel = sentinel
        self._buffer = ""
        self._lock = threading.Lock()
        self._closed = False

    def write(self, value: str):
        if not isinstance(value, str):
            raise TypeError("UCI stream accepts text only")
        with self._lock:
            if self._closed:
                raise BrokenPipeError("UCI stream is closed")
            self._buffer += value
            while "\n" in self._buffer:
                line, self._buffer = self._buffer.split("\n", 1)
                self._items.put(line + "\n")
        return len(value)

    def flush(self):
        with self._lock:
            if self._closed:
                return
            if self._buffer:
                self._items.put(self._buffer)
                self._buffer = ""

    def close(self):
        with self._lock:
            if self._closed:
                return
            if self._buffer:
                self._items.put(self._buffer)
                self._buffer = ""
            self._closed = True
            self._items.put(self._sentinel)


class _InProcessUCIProcess:
    """Small Popen-compatible adapter around pychess_engine.uci.uci_loop."""

    def __init__(self):
        self._input_items = queue.Queue()
        self._output_items = queue.Queue()
        self.stdin = _QueueWriter(self._input_items, _INPUT_END)
        self.stdout = _QueueReader(self._output_items, _OUTPUT_END)
        self.stderr = None
        self._stdout_writer = _QueueWriter(self._output_items, _OUTPUT_END)
        self._finished = threading.Event()
        self._returncode = None
        self._failure = None
        self._engine = None
        self._thread = threading.Thread(
            target=self._run,
            name="pychess-embedded-uci",
            daemon=True,
        )
        self._thread.start()

    def _run(self):
        engine = None
        try:
            from pychess_engine.uci import EngineState, uci_loop
            engine = EngineState()
            self._engine = engine
            input_stream = _QueueReader(self._input_items, _INPUT_END)
            uci_loop(
                engine=engine,
                input_stream=input_stream,
                output_stream=self._stdout_writer,
                error_stream=sys.stderr,
            )
            self._returncode = 0
        except BaseException as exc:
            self._failure = exc
            self._returncode = 1
            print(f"Embedded UCI stopped: {type(exc).__name__}: {exc}", file=sys.stderr)
        finally:
            # The UCI command loop can exit after its bounded stop timeout
            # while its Searcher thread is still running. Do not publish this
            # in-process adapter as exited until that nested worker has ended:
            # EngineBridge uses poll() as proof that session resources are safe
            # to release and that a replacement session may be started.
            if engine is not None:
                with engine.lock:
                    active_searcher = engine.active_searcher
                worker = getattr(active_searcher, "thread", None)
                if worker is not None and worker is not threading.current_thread():
                    worker.join()
            self._stdout_writer.close()
            self._finished.set()

    def poll(self):
        return None if not self._finished.is_set() else self._returncode

    def wait(self, timeout=None):
        if not self._finished.wait(timeout):
            raise subprocess.TimeoutExpired("embedded PyChess UCI", timeout)
        return self._returncode

    def terminate(self):
        if self.poll() is None:
            try:
                self.stdin.write("stop\nquit\n")
                self.stdin.flush()
            except (BrokenPipeError, OSError):
                self.stdin.close()

    def kill(self):
        """Request cooperative shutdown without pretending to kill a Python thread.

        Android embeds the UCI loop in this process. Python has no safe
        per-thread force-kill operation, so an unresponsive worker must remain
        attached to its session and EngineBridge must fail closed.
        """
        self.terminate()
        if self.poll() is None:
            raise OSError(
                "Cannot force-kill the in-process Android UCI worker; "
                "the worker has only received a cooperative stop request"
            )


def _ensure_started_in_process(self):
    session = self.session
    if session is not None and session["process"].poll() is None and session.get("ready"):
        return session
    if session is not None:
        self._shutdown_session(session)

    proc = _InProcessUCIProcess()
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


def start(web_root: str, port: int, session_token: str) -> str:
    """Start the loopback app with an Android-only session token."""
    global _HTTPD, _HTTP_THREAD, _PREVIOUS_HANDSHAKE_TIMEOUT, _PREVIOUS_WEB_ROOT
    session_token = _validate_session_token(session_token)
    root = Path(web_root).resolve()
    requested_port = int(port)
    if not 0 <= requested_port <= 65535:
        raise ValueError("Android host port must be in the range 0..65535")
    if not root.is_dir() or not (root / "index.html").is_file():
        raise FileNotFoundError(f"PyChess web assets not found in {root}")

    with _SERVER_LOCK:
        if _HTTPD is not None:
            active_token = getattr(_HTTPD, "session_token", None)
            if (
                not isinstance(active_token, str)
                or not hmac.compare_digest(active_token, session_token)
            ):
                raise RuntimeError("Android host is already running under a different session")
            active_root = getattr(_HTTPD, "web_root", None)
            if active_root != root:
                raise RuntimeError("Android host is already serving a different web asset version")
            actual_port = int(_HTTPD.server_address[1])
            if requested_port not in (0, actual_port):
                raise RuntimeError("Android host is already running on a different port")
            return f"http://127.0.0.1:{actual_port}/"

        previous_web_root = app.WEB_ROOT
        app.WEB_ROOT = root
        app.EngineBridge._ensure_started = _ensure_started_in_process
        previous_handshake_timeout = app.ENGINE.HANDSHAKE_TIMEOUT
        app.ENGINE.HANDSHAKE_TIMEOUT = max(
            previous_handshake_timeout, _ANDROID_HANDSHAKE_TIMEOUT
        )
        try:
            # Do not expose a healthy HTTP host before its embedded UCI engine
            # has completed the protocol handshake. The Android emulator uses
            # software CPU emulation, so its cold Python-engine startup needs a
            # larger bounded handshake window than desktop subprocess startup.
            app.ENGINE._ensure_started()
            httpd = app.BoundedThreadingHTTPServer(
                ("127.0.0.1", int(port)), app.Handler
            )
        except Exception:
            try:
                app.ENGINE.close()
            except Exception:
                pass
            app.EngineBridge._ensure_started = _ORIGINAL_ENSURE_STARTED
            app.ENGINE.HANDSHAKE_TIMEOUT = previous_handshake_timeout
            app.WEB_ROOT = previous_web_root
            raise
        _PREVIOUS_WEB_ROOT = previous_web_root
        httpd.session_token = session_token
        httpd.require_session_token = True
        httpd.web_root = root
        _PREVIOUS_HANDSHAKE_TIMEOUT = previous_handshake_timeout
        httpd.daemon_threads = True
        thread = threading.Thread(
            target=httpd.serve_forever,
            name="pychess-android-http",
            daemon=True,
        )
        try:
            # Publish the listener only after its serving thread has started.
            # If Thread.start() fails (for example, resource exhaustion), keep
            # the bound socket and embedded engine from becoming a false-ready
            # host that later shutdown() could wait on forever.
            thread.start()
        except BaseException as start_error:
            httpd.session_token = None
            try:
                httpd.server_close()
            except BaseException as cleanup_error:
                start_error.add_note(
                    f"HTTP socket cleanup also failed: {type(cleanup_error).__name__}: {cleanup_error}"
                )
            try:
                app.ENGINE.close()
            except BaseException as cleanup_error:
                start_error.add_note(
                    f"Embedded engine cleanup also failed: {type(cleanup_error).__name__}: {cleanup_error}"
                )
            finally:
                app.EngineBridge._ensure_started = _ORIGINAL_ENSURE_STARTED
                app.ENGINE.HANDSHAKE_TIMEOUT = previous_handshake_timeout
                app.WEB_ROOT = previous_web_root
                _PREVIOUS_HANDSHAKE_TIMEOUT = None
                _PREVIOUS_WEB_ROOT = None
            raise

        _HTTPD, _HTTP_THREAD = httpd, thread
        return f"http://127.0.0.1:{httpd.server_address[1]}/"


def stop():
    """Stop the embedded HTTP server and UCI worker before allowing a restart."""
    global _HTTPD, _HTTP_THREAD, _PREVIOUS_HANDSHAKE_TIMEOUT, _PREVIOUS_WEB_ROOT
    # Keep the same lock across startup and the *entire* teardown. Clearing
    # _HTTPD and releasing the lock before EngineBridge.close() allowed a new
    # Activity to start another server while the old host was still closing.
    with _SERVER_LOCK:
        httpd, thread = _HTTPD, _HTTP_THREAD
        try:
            if httpd is not None:
                httpd.shutdown()
        finally:
            try:
                # Closing the engine first unblocks accepted HTTP handlers
                # waiting on UCI work. Only then may server_close() drain
                # those handlers; reversing this order can deadlock teardown.
                app.ENGINE.close()
            finally:
                try:
                    if httpd is not None:
                        httpd.server_close()
                finally:
                    if httpd is not None:
                        httpd.session_token = None
                        httpd.require_session_token = True
                    app.EngineBridge._ensure_started = _ORIGINAL_ENSURE_STARTED
                    if _PREVIOUS_HANDSHAKE_TIMEOUT is not None:
                        app.ENGINE.HANDSHAKE_TIMEOUT = _PREVIOUS_HANDSHAKE_TIMEOUT
                        _PREVIOUS_HANDSHAKE_TIMEOUT = None
                    if _PREVIOUS_WEB_ROOT is not None:
                        app.WEB_ROOT = _PREVIOUS_WEB_ROOT
                        _PREVIOUS_WEB_ROOT = None
                    _HTTPD = None
                    _HTTP_THREAD = None
                    if thread is not None and thread is not threading.current_thread():
                        thread.join(timeout=2.0)
