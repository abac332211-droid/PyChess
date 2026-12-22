import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from educational_arrows.server import EngineBridge, EngineShuttingDownError


MOCK_ENGINE = r'''
import os
import sys
import threading
import time

log_path = os.environ["PCHESS_MOCK_LOG"]
release_path = os.environ["PCHESS_MOCK_RELEASE"]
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
                mode == "slow" or
                (mode == "slow_second" and index == 2) or
                (mode == "first_ignore_then_success" and starts == 1)
            )
            if slow_this:
                while not stop_event.is_set() and not os.path.exists(release_path):
                    time.sleep(0.005)
            else:
                time.sleep(0.035)

            if stop_event.is_set() and ignore_stop:
                return
            if mode in ("depth_zero", "depth_zero_unmarked"):
                if mode == "depth_zero":
                    emit("info string pychess-root-tablebase")
                emit("info depth 0 score cp 25 pv e2e4")
            else:
                for line in range(1, multipv + 1):
                    emit(
                        f"info depth 1 multipv {line} score cp {30 - line} "
                        "nodes 120 nps 3000 time 40 pv e2e4"
                    )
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
        from educational_arrows.server import build_uci_position_command
        from pychess_engine.position import Position, move_to_uci

        moves = ["g1f3", "g8f6", "f3g1", "f6g8"] * 2
        pos = Position(
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
        )
        for uci in moves:
            move = next(m for m in pos.legal_moves() if move_to_uci(m) == uci)
            pos.make_move(move)

        expected_command = build_uci_position_command(
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
            moves,
            expected_fen=pos.to_fen(),
        )
        self.assertIn(" moves " + " ".join(moves), expected_command)
        result = self.bridge.best_move(
            pos.to_fen(),
            depth=1,
            moves=moves,
            start_fen="rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
        )
        self.assertEqual(result, "e2e4")
        self.assertIn("CMD:" + expected_command, self.lines())

    def test_root_tablebase_depth_zero_info_is_retained_by_bridge(self):
        self.set_mode("depth_zero")
        token = self.bridge._begin_request()
        search_token, infos, bestmove = self.bridge._run_search(
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
            4, None, 1, token,
        )
        self.assertEqual(search_token, token)
        self.assertEqual(bestmove, "e2e4")
        self.assertEqual(infos[1]["depth"], 0)
        self.assertEqual(infos[1]["pv"], ["e2e4"])
        self.assertEqual(infos[1]["source"], "syzygy_root")


    def test_unmarked_depth_zero_info_is_not_claimed_as_syzygy(self):
        self.set_mode("depth_zero_unmarked")
        token = self.bridge._begin_request()
        search_token, infos, bestmove = self.bridge._run_search(
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
            4, None, 1, token,
        )
        self.assertEqual(search_token, token)
        self.assertEqual(bestmove, "e2e4")
        self.assertEqual(infos[1]["depth"], 0)
        self.assertNotIn("source", infos[1])

    def test_bridge_attaches_root_telemetry_without_changing_search_tuple(self):
        token = self.bridge._begin_request()
        search_token, infos, bestmove = self.bridge._run_search(
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
            1, None, 1, token,
        )

        self.assertEqual(search_token, token)
        self.assertEqual(bestmove, "e2e4")
        self.assertEqual(infos[1]["nodes"], 120)
        self.assertEqual(infos[1]["nps"], 3000)
        self.assertEqual(infos[1]["elapsedMs"], infos.telemetry["elapsedMs"])
        self.assertGreaterEqual(infos[1]["elapsedMs"], 0)
        self.assertEqual(infos[1]["stopReason"], "depth_reached")
        self.assertEqual(infos.telemetry["stopReason"], "depth_reached")

    def test_legacy_best_move_for_level_keeps_string_result_and_exposes_telemetry(self):
        with patch.object(
            self.bridge,
            "best_move_analysis_for_level",
            return_value={
                "move": "e2e4",
                "nodes": 250,
                "nps": 5000,
                "elapsedMs": 50,
                "stopReason": "depth_reached",
            },
        ):
            self.bridge.clear_last_search_telemetry()
            move = self.bridge.best_move_for_level(
                "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
                level=1,
            )

        self.assertEqual(move, "e2e4")
        self.assertEqual(self.bridge.last_search_telemetry(), {
            "nodes": 250,
            "nps": 5000,
            "elapsedMs": 50,
            "stopReason": "depth_reached",
        })

    def test_bridge_marks_search_that_returns_before_requested_depth(self):
        token = self.bridge._begin_request()
        _search_token, infos, _bestmove = self.bridge._run_search(
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
            2, None, 1, token,
        )

        self.assertEqual(infos[1]["depth"], 1)
        self.assertEqual(infos[1]["stopReason"], "stopped_before_requested_depth")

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

        # The short timeout above is the fault being injected. Restore the
        # normal handshake budget before verifying a clean process restart.
        self.bridge.HANDSHAKE_TIMEOUT = 0.4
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


    def test_stop_with_missing_stdin_fails_safely_and_close_reaps_child(self):
        session = self.bridge._ensure_started()
        process = session["process"]
        process.stdin.close()
        process.stdin = None
        with self.bridge.state_lock:
            self.bridge.busy = True
            self.bridge.active_search_id = 4242
            session["active_search_id"] = 4242

        self.assertFalse(self.bridge._send_stop_if_active(4242))
        self.assertFalse(self.bridge.shutting_down)
        self.bridge.close()
        self.assertTrue(self.bridge.shutting_down)
        self.assertIsNotNone(process.poll())
        self.assertIsNone(self.bridge.session)
        self.assertIsNone(self.bridge.process)

    def test_failed_stop_write_still_enforces_cancellation_deadline(self):
        self.set_mode("slow")
        token = self.bridge._begin_request()
        output, errors = [], []
        search_thread = threading.Thread(
            target=self.run_search_thread, args=(token, output, errors)
        )
        search_thread.start()
        self.wait_for_log("CMD:go depth 1")
        process = self.bridge.process
        reader = self.bridge.reader_thread
        process.stdin.close()
        process.stdin = None

        started_at = time.monotonic()
        self.bridge.invalidate(token)
        search_thread.join(timeout=1.5)

        self.assertFalse(search_thread.is_alive(), "failed STOP left search blocked")
        self.assertFalse(errors, errors)
        self.assertEqual(len(output), 1)
        self.assertEqual(output[0][2], "0000")
        self.assertLess(time.monotonic() - started_at, 1.5)
        self.assertIsNotNone(process.poll())
        self.assertFalse(reader.is_alive())
        self.assertIsNone(self.bridge.session)
        self.assertIsNone(self.bridge.process)

    def test_reader_thread_start_failure_reaps_child_and_allows_retry(self):
        real_popen = __import__("subprocess").Popen
        spawned = []

        def observed_popen(*args, **kwargs):
            process = real_popen(*args, **kwargs)
            spawned.append(process)
            return process

        real_start = threading.Thread.start

        def fail_reader_start(thread):
            if thread.name.startswith("uci-stdout-"):
                raise RuntimeError("injected reader start failure")
            return real_start(thread)

        with patch("educational_arrows.server.subprocess.Popen", side_effect=observed_popen):
            with patch.object(threading.Thread, "start", new=fail_reader_start):
                with self.assertRaisesRegex(RuntimeError, "injected reader start failure"):
                    self.bridge._ensure_started()

        self.assertEqual(len(spawned), 1)
        failed_process = spawned[0]
        self.assertIsNotNone(failed_process.poll())
        self.assertTrue(failed_process.stdin.closed)
        self.assertTrue(failed_process.stdout.closed)
        self.assertIsNone(self.bridge.session)
        self.assertIsNone(self.bridge.process)
        self.assertIsNone(self.bridge.reader_thread)

        recovered = self.bridge._ensure_started()
        self.assertIsNot(recovered["process"], failed_process)
        self.assertTrue(recovered["ready"])
        self.assertIsNone(recovered["process"].poll())

    def test_close_linearizes_with_blocked_popen_and_prevents_late_spawn(self):
        real_popen = __import__("subprocess").Popen
        popen_entered, release_popen, close_called, close_lock_attempt = (
            threading.Event(), threading.Event(), threading.Event(), threading.Event()
        )
        events, spawned, errors, output = [], [], [], []
        token = self.bridge._begin_request()

        class ObservedLock:
            def __init__(self):
                self.lock = threading.Lock()

            def acquire(self, *args, **kwargs):
                if threading.current_thread().name == "engine-close":
                    close_lock_attempt.set()
                return self.lock.acquire(*args, **kwargs)

            def release(self):
                return self.lock.release()

            def __enter__(self):
                self.acquire()
                return self

            def __exit__(self, exc_type, exc_value, traceback):
                self.release()
                if (
                    threading.current_thread().name == "engine-close"
                    and "shutdown-commit" not in events
                ):
                    events.append("shutdown-commit")

        self.bridge.state_lock = ObservedLock()

        def blocked_popen(*args, **kwargs):
            events.append("popen-enter")
            popen_entered.set()
            if not release_popen.wait(timeout=3.0):
                raise RuntimeError("test did not release Popen barrier")
            process = real_popen(*args, **kwargs)
            spawned.append(process)
            events.append("popen-return")
            return process

        def run_close():
            events.append("close-called")
            close_called.set()
            try:
                self.bridge.close()
            except Exception as exc:
                errors.append(exc)
            events.append("close-return")

        with patch("educational_arrows.server.subprocess.Popen", side_effect=blocked_popen):
            search = threading.Thread(target=self.run_search_thread, args=(token, output, errors), daemon=True)
            search.start()
            self.assertTrue(popen_entered.wait(timeout=2.0), "Popen barrier was not reached")
            closer = threading.Thread(target=run_close, name="engine-close", daemon=True)
            closer.start()
            self.assertTrue(close_called.wait(timeout=1.0))
            self.assertTrue(close_lock_attempt.wait(timeout=1.0), "close did not acquire state_lock")
            self.assertTrue(self.bridge.shutting_down, "shutdown must commit while Popen is blocked")
            state_acquired = self.bridge.state_lock.acquire(timeout=0.5)
            self.assertTrue(state_acquired, "state_lock remained held during blocked Popen")
            if state_acquired:
                self.bridge.state_lock.release()
            release_popen.set()
            closer.join(timeout=4.0)
            search.join(timeout=4.0)

        self.assertFalse(closer.is_alive(), "close() did not finish")
        self.assertFalse(search.is_alive(), "search handler did not finish")
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], EngineShuttingDownError, errors)
        self.assertEqual(len(spawned), 1)
        self.assertLess(events.index("shutdown-commit"), events.index("popen-return"), events)
        self.assertLess(events.index("popen-return"), events.index("close-return"), events)
        self.assertTrue(self.bridge.shutting_down)
        self.assertIsNotNone(spawned[0].poll(), "child survived completed close()")
        self.assertIsNone(self.bridge.session)
        self.assertIsNone(self.bridge.process)
        with self.assertRaises(RuntimeError):
            self.bridge._begin_request()
        with patch("educational_arrows.server.subprocess.Popen") as late_popen:
            with self.assertRaises(RuntimeError):
                self.bridge._ensure_started()
            late_popen.assert_not_called()

    def test_request_waiting_for_search_lock_cannot_spawn_after_shutdown(self):
        self.bridge.search_lock.acquire()
        token = self.bridge._begin_request()
        output, errors, spawn_calls = [], [], []
        try:
            with patch(
                "educational_arrows.server.subprocess.Popen",
                side_effect=lambda *args, **kwargs: spawn_calls.append((args, kwargs)),
            ):
                search = threading.Thread(target=self.run_search_thread, args=(token, output, errors), daemon=True)
                search.start()
                closer = threading.Thread(target=self.bridge.close, daemon=True)
                closer.start()
                deadline = time.monotonic() + 1.0
                while not self.bridge.shutting_down and time.monotonic() < deadline:
                    time.sleep(0.005)
                self.assertTrue(self.bridge.shutting_down)
                self.bridge.search_lock.release()
                search.join(timeout=2.0)
                closer.join(timeout=2.0)
                self.assertFalse(search.is_alive())
                self.assertFalse(closer.is_alive())
                self.assertFalse(errors, errors)
                self.assertEqual(spawn_calls, [])
                self.assertEqual(output[0][2], "0000")
        finally:
            if self.bridge.search_lock.locked():
                self.bridge.search_lock.release()

    def test_shutdown_is_permanent_and_close_is_idempotent(self):
        self.bridge.close()
        generation = self.bridge.generation
        self.bridge.close()
        self.assertEqual(self.bridge.generation, generation)
        self.assertTrue(self.bridge.shutting_down)
        with self.assertRaises(RuntimeError):
            self.bridge._begin_request()
        with self.assertRaises(RuntimeError):
            self.bridge._begin_client_request("browser", "after-close")
        with patch("educational_arrows.server.subprocess.Popen") as late_popen:
            with self.assertRaises(RuntimeError):
                self.bridge._ensure_started()
            late_popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
