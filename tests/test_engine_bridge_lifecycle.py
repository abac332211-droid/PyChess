import os
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from educational_arrows.server import EngineBridge, ProcessTerminationError


MOCK_ENGINE = r'''
import os
import sys
import threading
import time

log_path = os.environ["PCHESS_MOCK_LOG"]
release_path = os.environ["PCHESS_MOCK_RELEASE"]
stop_release_path = os.environ["PCHESS_MOCK_STOP_RELEASE"]
mode = os.environ.get("PCHESS_MOCK_MODE", "normal")
starts_path = os.environ["PCHESS_MOCK_STARTS"]


def log(message):
    with open(log_path, "a", encoding="utf-8") as output:
        output.write(message + "\n")
        output.flush()


def emit(message):
    log("OUT:" + message)
    print(message, flush=True)


try:
    starts = int(open(starts_path, encoding="utf-8").read())
except (OSError, ValueError):
    starts = 0
starts += 1
with open(starts_path, "w", encoding="utf-8") as output:
    output.write(str(starts))
log("PID:" + str(os.getpid()))
log("START:" + str(starts))

multipv = 1
go_number = 0
ready_count = 0
active_stop = None
ignore_stop = mode == "ignore_stop" or (mode == "first_ignore_then_success" and starts == 1)

for raw in sys.stdin:
    command = raw.strip()
    log("CMD:" + command)
    if command == "uci":
        if mode != "no_uciok":
            emit("id name MockUCI")
            emit("uciok")
    elif command.startswith("setoption name MultiPV value "):
        try:
            multipv = max(1, int(command.rsplit(" ", 1)[1]))
        except ValueError:
            multipv = 1
    elif command == "isready":
        ready_count += 1
        suppress_post_search_ready = (
            mode == "first_no_post_ready" and starts == 1 and ready_count >= 2
        )
        if mode != "no_readyok" and not suppress_post_search_ready:
            emit("readyok")
    elif command.startswith("position "):
        pass
    elif command.startswith("go "):
        go_number += 1
        stop_event = threading.Event()
        active_stop = stop_event
        this_go = go_number

        def search_worker(index, stop_event=stop_event):
            slow_this = (
                mode in ("slow", "slow_stop_hold") or
                (mode == "slow_second" and index == 2) or
                (mode == "first_ignore_then_success" and starts == 1)
            )
            if slow_this:
                # Emit UCI progress before holding the search so tests can
                # distinguish real search output from a dispatched "go".
                emit(f"info depth 1 multipv 1 score cp {30 - 1} pv e2e4")
                while not stop_event.is_set() and not os.path.exists(release_path):
                    time.sleep(0.005)
                if stop_event.is_set() and mode == "slow_stop_hold":
                    log("STOP_ACK_WAIT:" + str(index))
                    while not os.path.exists(stop_release_path):
                        time.sleep(0.005)
            else:
                time.sleep(0.035)

            if stop_event.is_set() and ignore_stop:
                return
            for line in range(1, multipv + 1):
                emit(f"info depth 1 multipv {line} score cp {30 - line} pv e2e4")
            emit("bestmove e2e4")

        threading.Thread(target=search_worker, args=(this_go,), daemon=True).start()
    elif command == "stop":
        if active_stop is not None:
            active_stop.set()
        if ignore_stop:
            continue
    elif command == "quit":
        break
'''


class TestEngineBridgeProcessLifecycle(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pychess-bridge-")
        root = Path(self.temp.name)
        self.engine_path = root / "mock_uci.py"
        self.engine_path.write_text(MOCK_ENGINE, encoding="utf-8")
        self.log_path = root / "engine.log"
        self.release_path = root / "release"
        self.starts_path = root / "starts"
        self.env_patch = patch.dict(os.environ, {
            "PCHESS_MOCK_LOG": str(self.log_path),
            "PCHESS_MOCK_RELEASE": str(self.release_path),
            "PCHESS_MOCK_STOP_RELEASE": str(root / "stop-release"),
            "PCHESS_MOCK_STARTS": str(self.starts_path),
            "PCHESS_MOCK_MODE": "normal",
        })
        self.env_patch.start()
        self.bridge = EngineBridge(self.engine_path)
        self.bridge.HANDSHAKE_TIMEOUT = 0.4
        self.bridge.STOP_TIMEOUT = 0.18
        self.bridge.SEARCH_TIMEOUT = 3.0

    def tearDown(self):
        try:
            self.bridge.close()
        finally:
            self.env_patch.stop()
            self.temp.cleanup()

    def set_mode(self, mode):
        os.environ["PCHESS_MOCK_MODE"] = mode

    def lines(self):
        try:
            return self.log_path.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return []

    def wait_for_log(self, prefix, timeout=2.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if any(line.startswith(prefix) for line in self.lines()):
                return
            time.sleep(0.005)
        self.fail(f"Timed out waiting for {prefix}; log={self.lines()}")

    def run_search_thread(self, token, output, errors):
        try:
            output.append(self.bridge._run_search(
                "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
                1, None, 1, token
            ))
        except Exception as exc:
            errors.append(exc)

    def test_handshake_failure_cleans_process_and_session_for_uciok_and_readyok(self):
        for mode in ("no_uciok", "no_readyok"):
            with self.subTest(mode=mode):
                self.set_mode(mode)
                errors = []
                thread = threading.Thread(
                    target=lambda: self._capture_start_error(errors),
                    daemon=True
                )
                thread.start()
                deadline = time.monotonic() + 1.0
                while self.bridge.process is None and time.monotonic() < deadline:
                    time.sleep(0.005)
                process = self.bridge.process
                thread.join(timeout=2.0)
                self.assertFalse(thread.is_alive())
                self.assertTrue(errors)
                self.assertIsInstance(errors[0], TimeoutError)
                self.assertIsNone(self.bridge.session)
                self.assertIsNone(self.bridge.process)
                self.assertIsNotNone(process)
                self.assertIsNotNone(process.poll())
                self.set_mode("normal")

    def _capture_start_error(self, errors):
        try:
            self.bridge._ensure_started()
        except Exception as exc:
            errors.append(exc)

    def test_best_move_sends_full_repetition_history_to_uci_position_command(self):
        from pychess_engine.position import Position, uci_to_move

        moves = ["g1f3", "g8f6", "f3g1", "f6g8"] * 2
        pos = Position(
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
        )
        for token in moves:
            pos.make_move(uci_to_move(pos, token))

        start_fen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
        expected_command = "position fen " + start_fen + " moves " + " ".join(moves)
        result = self.bridge.best_move(
            pos.to_fen(),
            depth=1,
            history=moves,
        )
        self.assertEqual(result, "e2e4")
        self.assertIn("CMD:" + expected_command, self.lines())

    def test_stop_waits_for_bestmove_before_isready(self):
        self.set_mode("slow")
        token = self.bridge._begin_request()
        output, errors = [], []
        thread = threading.Thread(target=self.run_search_thread, args=(token, output, errors))
        thread.start()
        self.wait_for_log("CMD:go depth 1")
        self.assertTrue(self.bridge.invalidate(token) > token)
        thread.join(timeout=3.0)
        self.assertFalse(thread.is_alive())
        self.assertFalse(errors, errors)
        log = self.lines()
        best_index = log.index("OUT:bestmove e2e4")
        ready_index = log.index("CMD:isready", log.index("CMD:go depth 1") + 1)
        self.assertLess(best_index, ready_index, log)
        self.assertEqual(output[0][2], "e2e4")


    def test_search_phase_tracks_go_dispatch_and_returns_idle(self):
        self.set_mode("slow")
        token = self.bridge._begin_request()
        output, errors = [], []
        thread = threading.Thread(
            target=self.run_search_thread,
            args=(token, output, errors),
            daemon=True,
        )
        thread.start()
        self.wait_for_log("CMD:go depth 1")
        self.wait_for_log("OUT:info depth 1 multipv 1 score cp 29 pv e2e4")
        deadline = time.monotonic() + 1.0
        phase = None
        while time.monotonic() < deadline:
            with self.bridge.state_lock:
                phase = self.bridge.search_phase
            if phase == "searching":
                break
            time.sleep(0.005)
        self.assertEqual(phase, "searching")

        self.release_path.write_text("release", encoding="utf-8")
        thread.join(timeout=3.0)
        self.assertFalse(thread.is_alive())
        self.assertFalse(errors, errors)
        with self.bridge.state_lock:
            self.assertFalse(self.bridge.busy)
            self.assertIsNone(self.bridge.active_search_id)
            self.assertEqual(self.bridge.search_phase, "idle")

    def test_late_cancel_of_search_a_does_not_stop_search_b(self):
        self.set_mode("slow_second")
        token_a, key_a, cancelled = self.bridge._begin_client_request("browser", 100)
        self.assertFalse(cancelled)
        output_a, errors_a = [], []
        thread_a = threading.Thread(target=self.run_search_thread, args=(token_a, output_a, errors_a))
        thread_a.start()
        thread_a.join(timeout=3.0)
        self.assertFalse(thread_a.is_alive())
        self.assertFalse(errors_a, errors_a)

        token_b, key_b, cancelled = self.bridge._begin_client_request("browser", 101)
        self.assertFalse(cancelled)
        output_b, errors_b = [], []
        thread_b = threading.Thread(target=self.run_search_thread, args=(token_b, output_b, errors_b))
        thread_b.start()
        self.wait_for_log("CMD:go depth 1")
        self.wait_for_log("START:1")
        # Wait for the second go to be received while B is still deliberately held.
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline and self.lines().count("CMD:go depth 1") < 2:
            time.sleep(0.005)
        self.assertEqual(self.lines().count("CMD:go depth 1"), 2, self.lines())
        result = self.bridge.cancel_request("browser", 100)
        self.assertTrue(result["stale"])
        self.assertFalse(any(line == "CMD:stop" for line in self.lines()), self.lines())
        self.release_path.write_text("release", encoding="utf-8")
        thread_b.join(timeout=3.0)
        self.assertFalse(thread_b.is_alive())
        self.assertFalse(errors_b, errors_b)
        self.assertEqual(output_b[0][2], "e2e4")
        self.assertFalse(any(line == "CMD:stop" for line in self.lines()), self.lines())
        with self.bridge.state_lock:
            self.bridge.request_search_ids.pop(key_a, None)
            self.bridge.request_search_ids.pop(key_b, None)

    def test_active_client_cancel_sends_stop_and_finishes_before_next_search(self):
        self.set_mode("slow")
        key_a = ("browser", "100")
        output_a, errors_a = [], []

        def run_client_search(request_id, output, errors):
            try:
                output.append(self.bridge.best_move(
                    "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
                    depth=1,
                    client_id="browser",
                    request_id=request_id,
                ))
            except Exception as exc:
                errors.append(exc)

        thread_a = threading.Thread(
            target=run_client_search,
            args=(100, output_a, errors_a),
            daemon=True,
        )
        thread_a.start()
        self.wait_for_log("CMD:go depth 1")
        self.wait_for_log("OUT:info depth 1 multipv 1 score cp 29 pv e2e4")

        deadline = time.monotonic() + 2.0
        phase = None
        token_a = None
        while time.monotonic() < deadline:
            with self.bridge.state_lock:
                phase = self.bridge.search_phase
                token_a = self.bridge.request_search_ids.get(key_a)
                active_id = self.bridge.active_search_id
            if phase == "searching" and token_a is not None and active_id == token_a:
                break
            time.sleep(0.005)
        self.assertIsNotNone(token_a)
        self.assertEqual((phase, active_id), ("searching", token_a))

        cancellation = self.bridge.cancel_request("browser", 100)
        self.assertTrue(cancellation["cancelled"], cancellation)
        self.wait_for_log("CMD:stop")
        thread_a.join(timeout=3.0)
        self.assertFalse(thread_a.is_alive())
        self.assertFalse(output_a)
        self.assertEqual(len(errors_a), 1)
        self.assertEqual(type(errors_a[0]).__name__, "StaleRequestError")
        with self.bridge.state_lock:
            self.assertFalse(self.bridge.busy)
            self.assertIsNone(self.bridge.active_search_id)
            self.assertEqual(self.bridge.search_phase, "idle")
            self.assertEqual(self.bridge.last_completed_search_id, token_a)
            self.assertEqual(self.bridge.last_stop_search_id, token_a)
            self.assertEqual(self.bridge.last_cancel["searchId"], token_a)
            self.assertTrue(self.bridge.last_cancel["stopSent"])
            self.assertEqual(self.bridge.stop_command_count, 1)
            sent_events = [event for event in self.bridge.stop_attempt_trace if event["sent"]]
            self.assertEqual(len(sent_events), 1, self.bridge.stop_attempt_trace)
            self.assertEqual(sent_events[0]["reason"], "explicit_cancel")
            self.assertEqual(sent_events[0]["source"], "cancel_request")
            self.assertEqual(sent_events[0]["requestId"], "100")
            self.assertFalse(sent_events[0]["alreadyStopSentForSearch"])
            self.assertFalse(sent_events[0]["searchCompletedBeforeAttempt"])
            self.assertEqual(sent_events[0]["lastCompletedSearchId"], None)

        # B may start only after A returned bestmove and post-search readyok.
        # The mock process snapshots its mode at process start, so explicitly
        # release the second go rather than mutating the parent environment.
        self.release_path.write_text("release", encoding="utf-8")
        output_b, errors_b = [], []
        thread_b = threading.Thread(
            target=run_client_search,
            args=(101, output_b, errors_b),
            daemon=True,
        )
        thread_b.start()
        thread_b.join(timeout=3.0)
        self.assertFalse(thread_b.is_alive())
        self.assertFalse(errors_b, errors_b)
        self.assertEqual(output_b, ["e2e4"])

        log = self.lines()
        first_go = log.index("CMD:go depth 1")
        stop = log.index("CMD:stop", first_go)
        first_bestmove = log.index("OUT:bestmove e2e4", stop)
        ready_after_a = log.index("CMD:isready", first_bestmove)
        second_go = log.index("CMD:go depth 1", ready_after_a)
        self.assertLess(stop, first_bestmove, log)
        self.assertLess(first_bestmove, ready_after_a, log)
        self.assertLess(ready_after_a, second_go, log)

    def test_cancel_search_a_then_cancel_search_b_sends_new_stop_for_b(self):
        self.set_mode("slow_stop_hold")
        fen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"

        def run_client_search(request_id, output, errors):
            try:
                output.append(self.bridge.best_move(
                    fen,
                    depth=1,
                    client_id="browser",
                    request_id=request_id,
                ))
            except Exception as exc:
                errors.append(exc)

        key_a = ("browser", "801")
        output_a, errors_a = [], []
        thread_a = threading.Thread(
            target=run_client_search,
            args=(801, output_a, errors_a),
            daemon=True,
        )
        thread_a.start()
        self.wait_for_log("CMD:go depth 1")
        self.wait_for_log("OUT:info depth 1 multipv 1 score cp 29 pv e2e4")

        deadline = time.monotonic() + 2.0
        token_a = None
        active_id = None
        phase = None
        while time.monotonic() < deadline:
            with self.bridge.state_lock:
                token_a = self.bridge.request_search_ids.get(key_a)
                active_id = self.bridge.active_search_id
                phase = self.bridge.search_phase
            if token_a is not None and active_id == token_a and phase == "searching":
                break
            time.sleep(0.005)
        self.assertIsNotNone(token_a)
        self.assertEqual((active_id, phase), (token_a, "searching"))

        cancelled_a = self.bridge.cancel_request("browser", 801)
        self.assertTrue(cancelled_a["cancelled"], cancelled_a)
        self.wait_for_log("CMD:stop")
        self.wait_for_log("STOP_ACK_WAIT:1")
        Path(os.environ["PCHESS_MOCK_STOP_RELEASE"]).write_text("release", encoding="utf-8")

        thread_a.join(timeout=3.0)
        self.assertFalse(thread_a.is_alive())
        self.assertFalse(output_a)
        self.assertEqual(len(errors_a), 1, errors_a)
        self.assertEqual(type(errors_a[0]).__name__, "StaleRequestError")

        log = self.lines()
        first_go = log.index("CMD:go depth 1")
        first_stop = log.index("CMD:stop", first_go)
        first_bestmove = log.index("OUT:bestmove e2e4", first_stop)
        ready_after_a = log.index("CMD:isready", first_bestmove)
        readyok_after_a = log.index("OUT:readyok", ready_after_a)
        self.assertLess(first_stop, first_bestmove, log)
        self.assertLess(first_bestmove, ready_after_a, log)
        self.assertLess(ready_after_a, readyok_after_a, log)
        with self.bridge.state_lock:
            self.assertFalse(self.bridge.busy)
            self.assertIsNone(self.bridge.active_search_id)
            self.assertEqual(self.bridge.search_phase, "idle")
            self.assertEqual(self.bridge.last_completed_search_id, token_a)
            self.assertEqual(self.bridge.last_stop_search_id, token_a)
            self.assertEqual(self.bridge.stop_command_count, 1)
            self.assertEqual(self.bridge.last_cancel["searchId"], token_a)
            self.assertTrue(self.bridge.last_cancel["stopSent"])
            self.assertIsNone(self.bridge.session["stop_sent_search_id"])

        # A's stop latch is cleared only after its bestmove/readyok cycle.
        # Hold B separately so its active stop latch can be observed.
        stop_release_path = Path(os.environ["PCHESS_MOCK_STOP_RELEASE"])
        self.assertTrue(stop_release_path.exists())
        stop_release_path.unlink()

        # B starts only after A's bestmove/isready/readyok cycle completed.
        key_b = ("browser", "802")
        output_b, errors_b = [], []
        thread_b = threading.Thread(
            target=run_client_search,
            args=(802, output_b, errors_b),
            daemon=True,
        )
        thread_b.start()

        deadline = time.monotonic() + 2.0
        token_b = None
        active_id = None
        phase = None
        while time.monotonic() < deadline:
            log = self.lines()
            with self.bridge.state_lock:
                token_b = self.bridge.request_search_ids.get(key_b)
                active_id = self.bridge.active_search_id
                phase = self.bridge.search_phase
            progress_count = sum(
                line == "OUT:info depth 1 multipv 1 score cp 29 pv e2e4"
                for line in log
            )
            if (
                log.count("CMD:go depth 1") == 2
                and progress_count >= 2
                and token_b is not None
                and active_id == token_b
                and phase == "searching"
            ):
                break
            time.sleep(0.005)
        self.assertIsNotNone(token_b)
        self.assertNotEqual(token_a, token_b)
        self.assertEqual((active_id, phase), (token_b, "searching"))
        with self.bridge.state_lock:
            self.assertIsNone(self.bridge.session["stop_sent_search_id"])

        cancelled_b = self.bridge.cancel_request("browser", 802)
        self.assertTrue(cancelled_b["cancelled"], cancelled_b)
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and self.lines().count("CMD:stop") < 2:
            time.sleep(0.005)
        self.assertEqual(self.lines().count("CMD:stop"), 2, self.lines())
        self.wait_for_log("STOP_ACK_WAIT:2")
        # B is held before bestmove: prove the second stop is latched to B.
        with self.bridge.state_lock:
            self.assertIsNone(self.bridge.session["stop_sent_search_id"])
            self.assertEqual(self.bridge.last_stop_search_id, token_b)
            self.assertEqual(self.bridge.stop_command_count, 2)
            self.assertEqual(self.bridge.last_cancel["searchId"], token_b)
            self.assertTrue(self.bridge.last_cancel["stopSent"])
        stop_release_path.write_text("release", encoding="utf-8")

        thread_b.join(timeout=3.0)
        self.assertFalse(thread_b.is_alive())
        self.assertFalse(output_b)
        self.assertEqual(len(errors_b), 1, errors_b)
        self.assertEqual(type(errors_b[0]).__name__, "StaleRequestError")

        log = self.lines()
        go_positions = [i for i, line in enumerate(log) if line == "CMD:go depth 1"]
        self.assertEqual(len(go_positions), 2, log)
        second_go = go_positions[1]
        second_stop = log.index("CMD:stop", second_go)
        second_bestmove = log.index("OUT:bestmove e2e4", second_stop)
        ready_after_b = log.index("CMD:isready", second_bestmove)
        readyok_after_b = log.index("OUT:readyok", ready_after_b)
        self.assertLess(readyok_after_a, second_go, log)
        self.assertLess(second_go, second_stop, log)
        self.assertLess(second_stop, second_bestmove, log)
        self.assertLess(second_bestmove, ready_after_b, log)
        self.assertLess(ready_after_b, readyok_after_b, log)
        self.assertEqual(log.count("CMD:stop"), 2, log)
        self.assertFalse(any(line.startswith("OVERLAP:") for line in log), log)

        with self.bridge.state_lock:
            self.assertFalse(self.bridge.busy)
            self.assertIsNone(self.bridge.active_search_id)
            self.assertEqual(self.bridge.search_phase, "idle")
            self.assertEqual(self.bridge.last_completed_search_id, token_b)
            self.assertEqual(self.bridge.last_stop_search_id, token_b)
            self.assertEqual(self.bridge.stop_command_count, 2)
            self.assertEqual(self.bridge.last_cancel["searchId"], token_b)
            self.assertTrue(self.bridge.last_cancel["stopSent"])
            self.assertEqual(self.bridge.session["stop_sent_search_id"], token_b)
            sent_events = [
                dict(event) for event in self.bridge.stop_attempt_trace
                if event["sent"]
            ]
            self.assertEqual(len(sent_events), 2, self.bridge.stop_attempt_trace)
            self.assertEqual(
                [event["searchId"] for event in sent_events],
                [token_a, token_b],
                self.bridge.stop_attempt_trace,
            )
            self.assertEqual(
                [event["requestId"] for event in sent_events],
                ["801", "802"],
                self.bridge.stop_attempt_trace,
            )
            self.assertEqual(
                [event["source"] for event in sent_events],
                ["cancel_request", "cancel_request"],
                self.bridge.stop_attempt_trace,
            )

    def test_cancelled_search_superseded_by_new_request_does_not_send_duplicate_stop(self):
        self.set_mode("slow_stop_hold")
        key_a = ("browser", "200")
        output_a, errors_a = [], []

        def run_client_search(request_id, output, errors):
            try:
                output.append(self.bridge.best_move(
                    "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
                    depth=1,
                    client_id="browser",
                    request_id=request_id,
                ))
            except Exception as exc:
                errors.append(exc)

        thread_a = threading.Thread(
            target=run_client_search,
            args=(200, output_a, errors_a),
            daemon=True,
        )
        thread_a.start()
        self.wait_for_log("CMD:go depth 1")
        self.wait_for_log("OUT:info depth 1 multipv 1 score cp 29 pv e2e4")

        deadline = time.monotonic() + 2.0
        token_a = None
        active_id = None
        phase = None
        while time.monotonic() < deadline:
            with self.bridge.state_lock:
                token_a = self.bridge.request_search_ids.get(key_a)
                active_id = self.bridge.active_search_id
                phase = self.bridge.search_phase
            if token_a is not None and active_id == token_a and phase == "searching":
                break
            time.sleep(0.005)
        self.assertEqual((active_id, phase), (token_a, "searching"))

        cancelled = self.bridge.cancel_request("browser", 200)
        self.assertTrue(cancelled["cancelled"], cancelled)
        self.wait_for_log("CMD:stop")
        self.wait_for_log("STOP_ACK_WAIT:1")

        # Repeat the explicit cancel and supersede A while it is still held
        # before bestmove. Neither path may write a second UCI stop for A.
        repeated = self.bridge.cancel_request("browser", 200)
        self.assertTrue(repeated["stale"], repeated)
        token_b, key_b, cancelled_b = self.bridge._begin_client_request("browser", 201)
        self.assertFalse(cancelled_b)
        self.assertNotEqual(token_a, token_b)
        self.assertEqual(self.lines().count("CMD:stop"), 1, self.lines())
        with self.bridge.state_lock:
            trace = [dict(event) for event in self.bridge.stop_attempt_trace]
            self.assertEqual(self.bridge.stop_command_count, 1)
        sent = [event for event in trace if event["sent"]]
        suppressed = [
            event for event in trace
            if event["outcome"] == "suppressed_already_sent_for_search"
        ]
        self.assertEqual(len(sent), 1, trace)
        self.assertEqual(sent[0]["searchId"], token_a, trace)
        self.assertEqual(sent[0]["requestId"], "200", trace)
        self.assertEqual(sent[0]["reason"], "explicit_cancel", trace)
        self.assertEqual(sent[0]["source"], "cancel_request", trace)
        self.assertEqual(len(suppressed), 1, trace)
        self.assertEqual(suppressed[0]["searchId"], token_a, trace)
        self.assertEqual(suppressed[0]["requestId"], "200", trace)
        self.assertEqual(suppressed[0]["reason"], "superseded_by_client_request", trace)
        self.assertEqual(suppressed[0]["source"], "_begin_client_request", trace)
        self.assertEqual(suppressed[0]["triggerRequestId"], "201", trace)
        self.assertTrue(suppressed[0]["alreadyStopSentForSearch"], trace)
        self.assertFalse(suppressed[0]["searchCompletedBeforeAttempt"], trace)
        self.assertEqual(suppressed[0]["lastCompletedSearchId"], None, trace)

        # Release A explicitly; B must wait until bestmove and readyok.
        Path(os.environ["PCHESS_MOCK_STOP_RELEASE"]).write_text("release", encoding="utf-8")
        thread_a.join(timeout=3.0)
        self.assertFalse(thread_a.is_alive())
        self.assertFalse(output_a)
        self.assertEqual(len(errors_a), 1, errors_a)
        self.assertEqual(type(errors_a[0]).__name__, "StaleRequestError")

        output_b, errors_b = [], []
        thread_b = threading.Thread(
            target=self.run_search_thread,
            args=(token_b, output_b, errors_b),
            daemon=True,
        )
        thread_b.start()
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and self.lines().count("CMD:go depth 1") < 2:
            time.sleep(0.005)
        self.assertEqual(self.lines().count("CMD:go depth 1"), 2, self.lines())
        self.release_path.write_text("release", encoding="utf-8")
        thread_b.join(timeout=3.0)
        self.assertFalse(thread_b.is_alive())
        self.assertFalse(errors_b, errors_b)
        self.assertEqual(output_b[0][2], "e2e4")

        log = self.lines()
        first_go = log.index("CMD:go depth 1")
        first_stop = log.index("CMD:stop", first_go)
        stop_wait = log.index("STOP_ACK_WAIT:1", first_stop)
        first_bestmove = log.index("OUT:bestmove e2e4", stop_wait)
        ready_after_a = log.index("CMD:isready", first_bestmove)
        ready_ok_after_a = log.index("OUT:readyok", ready_after_a)
        go_positions = [i for i, line in enumerate(log) if line == "CMD:go depth 1"]
        self.assertEqual(len(go_positions), 2, log)
        self.assertLess(first_stop, stop_wait, log)
        self.assertLess(stop_wait, first_bestmove, log)
        self.assertLess(first_bestmove, ready_after_a, log)
        self.assertLess(ready_after_a, ready_ok_after_a, log)
        self.assertLess(ready_ok_after_a, go_positions[1], log)
        self.assertEqual(log.count("CMD:stop"), 1, log)
        self.assertFalse(any(line.startswith("OVERLAP:") for line in log), log)
        with self.bridge.state_lock:
            self.bridge.request_search_ids.pop(key_a, None)
            self.bridge.request_search_ids.pop(key_b, None)

    def test_cancel_after_completed_client_search_does_not_send_stop(self):
        result = self.bridge.best_move(
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
            depth=1,
            client_id="browser",
            request_id=300,
        )
        self.assertEqual(result, "e2e4")
        with self.bridge.state_lock:
            completed_search_id = self.bridge.last_completed_search_id
            stop_count_before = self.bridge.stop_command_count
            self.assertFalse(self.bridge.busy)
            self.assertIsNone(self.bridge.active_search_id)
            self.assertNotIn(("browser", "300"), self.bridge.request_search_ids)
        self.assertIn("OUT:bestmove e2e4", self.lines())
        self.assertIn("CMD:isready", self.lines())
        self.assertIn("OUT:readyok", self.lines())

        cancellation = self.bridge.cancel_request("browser", 300)
        self.assertEqual(cancellation["generation"], self.bridge.generation)
        with self.bridge.state_lock:
            self.assertEqual(self.bridge.last_completed_search_id, completed_search_id)
            self.assertEqual(self.bridge.stop_command_count, stop_count_before)
            self.assertFalse(self.bridge.last_cancel["stopSent"])
            self.assertIsNone(self.bridge.active_search_id)
        self.assertNotIn("CMD:stop", self.lines())
        with self.bridge.state_lock:
            # The cancel-before-start tombstone is not needed once this test's
            # completed request identity has been checked.
            self.bridge.cancelled_request_ids.discard(("browser", "300"))

    def test_cancel_arriving_before_request_is_tombstoned_not_applied_to_new_search(self):
        before = self.bridge.generation
        result = self.bridge.cancel_request("browser", 404)
        self.assertTrue(result["cancelled"])
        token, key, cancelled = self.bridge._begin_client_request("browser", 404)
        self.assertTrue(cancelled)
        self.assertIsNone(token)
        self.assertEqual(self.bridge.generation, before)
        with self.bridge.state_lock:
            self.assertNotIn(key, self.bridge.request_search_ids)

    def test_stop_timeout_kills_old_process_then_next_request_restarts_cleanly(self):
        self.set_mode("first_ignore_then_success")
        self.bridge.SEARCH_TIMEOUT = 0.12
        token = self.bridge._begin_request()
        output, errors = [], []
        thread = threading.Thread(target=self.run_search_thread, args=(token, output, errors))
        thread.start()
        self.wait_for_log("CMD:go depth 1")
        old_process = self.bridge.process
        thread.join(timeout=3.0)
        self.assertFalse(thread.is_alive())
        self.assertTrue(errors)
        self.assertIsInstance(errors[0], TimeoutError)
        self.assertIsNotNone(old_process.poll())
        self.assertIsNone(self.bridge.session)
        self.assertIsNone(self.bridge.process)

        token2 = self.bridge._begin_request()
        result = self.bridge._run_search(
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
            1, None, 1, token2
        )
        self.assertEqual(result[2], "e2e4")
        self.assertEqual(self.lines().count("START:2"), 1)
        self.assertNotEqual(result[0], token)

    def test_post_bestmove_readyok_timeout_reaps_session_and_restarts_cleanly(self):
        self.set_mode("first_no_post_ready")
        self.bridge.HANDSHAKE_TIMEOUT = 0.12
        first_session = self.bridge._ensure_started()
        old_process = first_session["process"]
        old_queue = first_session["output_queue"]
        old_reader = first_session["reader_thread"]
        old_process_id = first_session["process_id"]
        self.assertTrue(first_session["ready"])

        token = self.bridge._begin_request()
        with self.assertRaises(TimeoutError):
            self.bridge._run_search(
                "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
                1, None, 1, token
            )

        self.assertIn("OUT:bestmove e2e4", self.lines())
        self.assertIsNotNone(old_process.poll())
        self.assertIsNone(self.bridge.session)
        self.assertIsNone(self.bridge.process)
        self.assertTrue(old_process.stdin.closed)
        self.assertTrue(old_process.stdout.closed)
        self.assertFalse(old_reader.is_alive())
        self.assertFalse(first_session["ready"])

        token2 = self.bridge._begin_request()
        result = self.bridge._run_search(
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
            1, None, 1, token2
        )
        second_session = self.bridge.session
        self.assertEqual(result[2], "e2e4")
        self.assertIsNotNone(second_session)
        self.assertNotEqual(second_session["process_id"], old_process_id)
        self.assertIsNot(second_session["output_queue"], old_queue)
        old_queue.put((old_process_id, "bestmove h7h5"))
        with self.assertRaises(TimeoutError):
            self.bridge._next_line(second_session, 0.03)
        self.assertIsNone(second_session["process"].poll())
        self.bridge.close()
        self.bridge.close()

    def test_cancel_timeout_returns_stale_and_reaps_process_not_504(self):
        self.set_mode("first_ignore_then_success")
        token = self.bridge._begin_request()
        output, errors = [], []
        thread = threading.Thread(target=self.run_search_thread, args=(token, output, errors))
        thread.start()
        self.wait_for_log("CMD:go depth 1")
        old_process = self.bridge.process
        self.bridge.invalidate(token)
        thread.join(timeout=3.0)
        self.assertFalse(thread.is_alive())
        self.assertFalse(errors, errors)
        self.assertIsNotNone(old_process.poll())
        self.assertIsNone(self.bridge.session)
        self.assertEqual(output[0][0], token)
        self.assertEqual(output[0][1], {})
        self.assertEqual(output[0][2], "0000")

    def test_termination_failure_retains_session_and_prevents_replacement(self):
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

        process = UnkillableProcess()
        session = {
            "process": process,
            "process_id": 999,
            "ready": True,
            "reader_thread": None,
            "active_search_id": "still-running",
        }
        with self.bridge.state_lock:
            self.bridge.session = session
            self.bridge.process = process
            self.bridge.reader_thread = None
            self.bridge.active_search_id = "still-running"
            self.bridge.busy = True

        with self.assertRaises(ProcessTerminationError):
            self.bridge._shutdown_session(session)

        self.assertIs(self.bridge.session, session)
        self.assertIs(self.bridge.process, process)
        self.assertFalse(session["ready"])
        self.assertEqual(self.bridge.active_search_id, "still-running")
        self.assertTrue(self.bridge.busy)

        with patch("educational_arrows.server.subprocess.Popen") as start_process:
            with self.assertRaises(ProcessTerminationError):
                self.bridge._ensure_started()
            start_process.assert_not_called()

        # The fake process was not spawned; clear injected state for tearDown.
        with self.bridge.state_lock:
            self.bridge.session = None
            self.bridge.process = None
            self.bridge.active_search_id = None
            self.bridge.busy = False

    def test_old_stdout_queue_is_isolated_after_process_restart(self):
        first = self.bridge._ensure_started()
        old_queue = first["output_queue"]
        first_id = first["process_id"]
        self.bridge._shutdown_session(first)
        second = self.bridge._ensure_started()
        self.assertIsNot(old_queue, second["output_queue"])
        self.assertNotEqual(first_id, second["process_id"])
        old_queue.put((first_id, "bestmove h7h5"))
        with self.assertRaises(TimeoutError):
            self.bridge._next_line(second, 0.04)
        self.assertIsNone(second["process"].poll())

    def test_close_during_search_uses_one_stdout_reader_and_joins_threads(self):
        self.set_mode("slow")
        token = self.bridge._begin_request()
        output, errors = [], []
        thread = threading.Thread(target=self.run_search_thread, args=(token, output, errors))
        thread.start()
        self.wait_for_log("CMD:go depth 1")
        process = self.bridge.process
        reader = self.bridge.reader_thread
        self.bridge.close()
        thread.join(timeout=2.0)
        self.assertFalse(thread.is_alive())
        self.assertFalse(errors, errors)
        self.assertIsNotNone(process.poll())
        self.assertFalse(reader.is_alive())
        self.assertIsNone(self.bridge.session)
        self.assertIsNone(self.bridge.process)


if __name__ == "__main__":
    unittest.main()
