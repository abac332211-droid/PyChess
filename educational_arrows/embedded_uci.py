"""In-process UCI worker used on Android where child processes are unavailable.

The bridge exposes the small subset of the Popen text-pipe API which EngineBridge
uses. The engine still speaks the same UCI text protocol; only the transport differs.
"""
from __future__ import annotations

import io
import queue
import threading
import subprocess

from pychess_engine.uci import EngineState, uci_loop


class _CommandPipe:
    def __init__(self):
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._buffer = ""
        self._lock = threading.Lock()
        self._closed = False

    def write(self, value: str) -> int:
        if not isinstance(value, str):
            raise TypeError("UCI command pipe accepts text only")
        with self._lock:
            if self._closed:
                raise BrokenPipeError("UCI command pipe is closed")
            self._buffer += value
            while "\n" in self._buffer:
                line, self._buffer = self._buffer.split("\n", 1)
                self._queue.put(line + "\n")
        return len(value)

    def flush(self) -> None:
        with self._lock:
            if self._closed:
                raise BrokenPipeError("UCI command pipe is closed")
            if self._buffer:
                self._queue.put(self._buffer)
                self._buffer = ""

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            if self._buffer:
                self._queue.put(self._buffer)
                self._buffer = ""
            self._closed = True
            self._queue.put(None)

    def __iter__(self):
        while True:
            line = self._queue.get()
            if line is None:
                return
            yield line


class _OutputPipe:
    def __init__(self):
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._buffer = ""
        self._lock = threading.Lock()
        self._closed = False

    def write(self, value: str) -> int:
        if not isinstance(value, str):
            value = str(value)
        with self._lock:
            if self._closed:
                raise BrokenPipeError("UCI output pipe is closed")
            self._buffer += value
            while "\n" in self._buffer:
                line, self._buffer = self._buffer.split("\n", 1)
                self._queue.put(line + "\n")
        return len(value)

    def flush(self) -> None:
        with self._lock:
            if self._closed:
                return
            if self._buffer:
                self._queue.put(self._buffer + "\n")
                self._buffer = ""

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            if self._buffer:
                self._queue.put(self._buffer + "\n")
                self._buffer = ""
            self._closed = True
            self._queue.put(None)

    def __iter__(self):
        while True:
            line = self._queue.get()
            if line is None:
                return
            yield line


class EmbeddedUCIProcess:
    """A thread-backed, text-pipe-compatible UCI process adapter."""

    def __init__(self):
        self.stdin = _CommandPipe()
        self.stdout = _OutputPipe()
        self.stderr = None
        self._error_stream = io.StringIO()
        self._returncode: int | None = None
        self._thread = threading.Thread(
            target=self._run,
            name="pychess-embedded-uci",
            daemon=True,
        )
        self._thread.start()

    def _run(self) -> None:
        code = 0
        try:
            uci_loop(
                EngineState(),
                input_stream=self.stdin,
                output_stream=self.stdout,
                error_stream=self._error_stream,
            )
        except BaseException:
            code = 1
        finally:
            self._returncode = code
            self.stdout.close()

    def poll(self) -> int | None:
        if self._thread.is_alive():
            return None
        return self._returncode if self._returncode is not None else 0

    def wait(self, timeout: float | None = None) -> int:
        self._thread.join(timeout)
        if self._thread.is_alive():
            raise subprocess.TimeoutExpired("embedded-pychess-uci", timeout)
        return self.poll() or 0

    def terminate(self) -> None:
        if self.poll() is None:
            try:
                self.stdin.write("quit\n")
                self.stdin.flush()
            except (BrokenPipeError, OSError):
                pass

    def kill(self) -> None:
        # Python threads cannot be killed safely. UCI quit requests a cooperative
        # search stop and is bounded by the engine's own stop checks.
        self.terminate()
