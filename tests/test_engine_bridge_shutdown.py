import queue
import subprocess
import threading
import unittest
from unittest.mock import patch

from educational_arrows.server import EngineBridge, ProcessTerminationError


class UnkillableProcess:
    stdin = None
    stdout = None
    stderr = None

    def poll(self):
        return None

    def terminate(self):
        return None

    def kill(self):
        return None

    def wait(self, timeout=None):
        raise subprocess.TimeoutExpired("mock-uci", timeout)


class ExitedProcess:
    stdin = None
    stderr = None

    def __init__(self, stdout):
        self.stdout = stdout

    def poll(self):
        return 0


class RecordingPipe:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class TestEngineBridgeShutdown(unittest.TestCase):
    def setUp(self):
        self.bridge = EngineBridge()

    def _attach_session(self, process, reader=None):
        output_queue = queue.Queue()
        session = {
            "process_id": 9001,
            "process": process,
            "output_queue": output_queue,
            "ready": True,
            "reader_thread": reader,
            "active_search_id": "active-search",
        }
        with self.bridge.state_lock:
            self.bridge.session = session
            self.bridge.process = process
            self.bridge.output_queue = output_queue
            self.bridge.reader_thread = reader
            self.bridge.active_search_id = "active-search"
            self.bridge.busy = True
        return session

    def _assert_replacement_is_refused(self):
        with patch("educational_arrows.server.subprocess.Popen") as start_process:
            with self.assertRaises(ProcessTerminationError):
                self.bridge._ensure_started()
            start_process.assert_not_called()

    def test_unkillable_child_retains_session_and_refuses_replacement(self):
        process = UnkillableProcess()
        session = self._attach_session(process)

        with self.assertRaises(ProcessTerminationError):
            self.bridge._shutdown_session(session)

        self.assertIs(self.bridge.session, session)
        self.assertIs(self.bridge.process, process)
        self.assertIs(self.bridge.output_queue, session["output_queue"])
        self.assertFalse(session["ready"])
        self.assertEqual(self.bridge.active_search_id, "active-search")
        self.assertTrue(self.bridge.busy)
        self._assert_replacement_is_refused()

        # No real process was spawned; remove only this synthetic fixture.
        with self.bridge.state_lock:
            self.bridge.session = None
            self.bridge.process = None
            self.bridge.reader_thread = None
            self.bridge.active_search_id = None
            self.bridge.busy = False

    def test_live_stdout_reader_retains_session_and_refuses_replacement(self):
        release_reader = threading.Event()
        reader_started = threading.Event()
        reader = threading.Thread(
            target=lambda: (reader_started.set(), release_reader.wait()),
            name="test-stuck-uci-stdout",
            daemon=True,
        )
        stdout = RecordingPipe()
        process = ExitedProcess(stdout)
        reader.start()
        self.assertTrue(reader_started.wait(timeout=1.0))
        session = self._attach_session(process, reader)

        try:
            with self.assertRaises(ProcessTerminationError):
                self.bridge._shutdown_session(session)

            self.assertTrue(reader.is_alive())
            self.assertFalse(stdout.closed)
            self.assertIs(self.bridge.session, session)
            self.assertIs(self.bridge.process, process)
            self.assertIs(self.bridge.reader_thread, reader)
            self.assertFalse(session["ready"])
            self.assertEqual(self.bridge.active_search_id, "active-search")
            self.assertTrue(self.bridge.busy)
            self._assert_replacement_is_refused()
        finally:
            release_reader.set()
            reader.join(timeout=1.0)

        self.assertFalse(reader.is_alive())
        # Once the exact old reader is proven stopped, cleanup may complete.
        self.bridge._shutdown_session(session)
        self.assertTrue(stdout.closed)
        self.assertIsNone(self.bridge.session)
        self.assertIsNone(self.bridge.process)
        self.assertIsNone(self.bridge.reader_thread)


if __name__ == "__main__":
    unittest.main()
