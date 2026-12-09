"""Android host adapter: run the existing UCI loop inside Chaquopy.

Desktop builds continue to use EngineBridge's normal child process. Android uses
this adapter because an embedded Python runtime cannot start a second CPython
executable with subprocess.Popen.
"""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
from http.server import ThreadingHTTPServer

from . import server as app


_INPUT_END = object()
_OUTPUT_END = object()
_SERVER_LOCK = threading.Lock()
_HTTPD = None
_HTTP_THREAD = None
_HOST_SESSION_ID = None
_HOST_SESSION_COUNTER = 0
_HOST_STOPPING = True
_REQUEST_SOCKET_TIMEOUT_SECONDS = 15
_ORIGINAL_ENSURE_STARTED = app.EngineBridge._ensure_started


class _DrainingThreadingHTTPServer(ThreadingHTTPServer):
    """Wait for accepted request handlers to finish before restoring the engine bridge."""

    daemon_threads = False
    block_on_close = True

    def get_request(self):
        request, client_address = super().get_request()
        request.settimeout(_REQUEST_SOCKET_TIMEOUT_SECONDS)
        return request, client_address


class _QueueReader:
    def __init__(self, items: queue.Queue, sentinel: object):
        self._items = items
        self._sentinel = sentinel

    def __iter__(self):
        return self

    def __next__(self):
        item = self._items.get()
        if item is self._sentinel:
            raise StopIteration
        return item

    def close(self):
        return None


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
        self._thread = threading.Thread(
            target=self._run,
            name="pychess-embedded-uci",
            daemon=True,
        )
        self._thread.start()

    def _run(self):
        try:
            from pychess_engine.uci import uci_loop
            input_stream = _QueueReader(self._input_items, _INPUT_END)
            uci_loop(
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
                self.stdin.write("quit\n")
                self.stdin.flush()
            except (BrokenPipeError, OSError):
                self.stdin.close()

    def kill(self):
        self.terminate()


def _ensure_started_in_process(self):
    if _HOST_STOPPING:
        raise RuntimeError("Android embedded host is stopping")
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


def start(web_root: str, port: int = 18765, session_id: str | None = None) -> str:
    """Start the loopback server and assign ownership to the calling activity."""
    global _HTTPD, _HTTP_THREAD, _HOST_SESSION_ID, _HOST_SESSION_COUNTER, _HOST_STOPPING
    with _SERVER_LOCK:
        if session_id is None:
            _HOST_SESSION_COUNTER += 1
            session_id = f"python-session-{_HOST_SESSION_COUNTER}"

        if _HTTPD is not None:
            # A newly-created Activity may adopt the still-running in-process
            # server. Any delayed stop from its predecessor then becomes stale.
            _HOST_STOPPING = False
            _HOST_SESSION_ID = session_id
            return f"http://127.0.0.1:{_HTTPD.server_address[1]}/"

        root = Path(web_root).resolve()
        if not root.is_dir() or not (root / "index.html").is_file():
            raise FileNotFoundError(f"PyChess web assets not found in {root}")

        app.WEB_ROOT = root
        _HOST_STOPPING = False
        app.EngineBridge._ensure_started = _ensure_started_in_process
        try:
            httpd = _DrainingThreadingHTTPServer(("127.0.0.1", int(port)), app.Handler)
        except Exception:
            _HOST_STOPPING = True
            app.EngineBridge._ensure_started = _ORIGINAL_ENSURE_STARTED
            raise
        thread = threading.Thread(
            target=httpd.serve_forever,
            name="pychess-android-http",
            daemon=True,
        )
        _HTTPD, _HTTP_THREAD, _HOST_SESSION_ID = httpd, thread, session_id
        thread.start()
        return f"http://127.0.0.1:{httpd.server_address[1]}/"


def stop(session_id: str | None = None) -> bool:
    """Stop the owned session, drain accepted handlers, then allow a later start."""
    global _HTTPD, _HTTP_THREAD, _HOST_SESSION_ID, _HOST_STOPPING
    with _SERVER_LOCK:
        if session_id is not None and session_id != _HOST_SESSION_ID:
            return False
        httpd, thread = _HTTPD, _HTTP_THREAD
        if httpd is None:
            return False

        # Close the engine-start gate before cancellation. Requests accepted
        # before shutdown but not yet inside EngineBridge must not fall through
        # to the desktop subprocess implementation after the bridge is closed.
        _HOST_STOPPING = True
        try:
            httpd.shutdown()
        finally:
            try:
                app.ENGINE.close()
            finally:
                try:
                    # Non-daemon request workers are joined here. The socket
                    # timeout bounds idle local clients; accepted handlers that
                    # need the engine now fail closed through the gate above.
                    httpd.server_close()
                finally:
                    app.EngineBridge._ensure_started = _ORIGINAL_ENSURE_STARTED
                    if thread is not None and thread is not threading.current_thread():
                        thread.join(timeout=2.0)
                    _HTTPD = None
                    _HTTP_THREAD = None
                    _HOST_SESSION_ID = None
        return True
