import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from educational_arrows.server import EngineBridge
from pychess_engine.position import Position, move_to_uci
from pychess_engine.uci import UCI_STOP_TIMEOUT_SECONDS


UCI_CHILD = r"""
import os
import time
from pathlib import Path

from pychess_engine.uci import EngineState, Searcher, uci_loop

root = Path(os.environ["PYCHESS_RECOVERY_TEST_ROOT"])
starts_file = root / "starts"
try:
    starts = int(starts_file.read_text(encoding="utf-8"))
except (OSError, ValueError):
    starts = 0
starts += 1
starts_file.write_text(str(starts), encoding="utf-8")

if starts == 1:
    def non_cooperative_search(self, max_depth=None):
        (root / "worker-entered").write_text("entered", encoding="utf-8")
        # Deliberately ignore Searcher._abort. The parent must reap this process;
        # waiting for or attempting to kill this Python thread is not sufficient.
        while True:
            time.sleep(0.01)

    Searcher.search_with_pv = non_cooperative_search

with (root / "uci-errors.log").open("w", encoding="utf-8") as error_stream:
    uci_loop(EngineState(), error_stream=error_stream)

if starts == 1:
    (root / "uci-loop-exited").write_text("exited", encoding="utf-8")
"""


class TestUCIProcessRecovery(unittest.TestCase):
    def _wait_for_file(self, path: Path, timeout: float = 5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if path.exists():
                return
            time.sleep(0.01)
        self.fail(f"Timed out waiting for child-process marker: {path.name}")

    @staticmethod
    def _run_search(bridge, token, output, errors):
        try:
            output.append(
                bridge._run_search(
                    "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
                    1,
                    None,
                    1,
                    token,
                )
            )
        except Exception as exc:
            errors.append(exc)

    def test_non_cooperative_uci_worker_is_reaped_before_replacement_process(self):
        with tempfile.TemporaryDirectory(prefix="pychess-uci-recovery-") as directory:
            root = Path(directory)
            engine_script = root / "uci_child.py"
            engine_script.write_text(UCI_CHILD, encoding="utf-8")

            with patch.dict(os.environ, {"PYCHESS_RECOVERY_TEST_ROOT": str(root)}):
                bridge = EngineBridge(engine_script)
                # Keep the production deadlines: the child UCI stop must expire
                # before the parent's independent process-recovery deadline.
                self.assertLess(UCI_STOP_TIMEOUT_SECONDS, bridge.STOP_TIMEOUT)

                output = []
                errors = []
                token = bridge._begin_request()
                search_thread = threading.Thread(
                    target=self._run_search,
                    args=(bridge, token, output, errors),
                    name="test-engine-bridge-search",
                )

                try:
                    search_thread.start()
                    self._wait_for_file(root / "worker-entered")

                    old_session = bridge.session
                    self.assertIsNotNone(old_session)
                    old_process = old_session["process"]
                    old_reader = old_session["reader_thread"]
                    old_process_id = old_session["process_id"]
                    old_queue = old_session["output_queue"]
                    self.assertIsNotNone(old_process.poll())

                    # Cancellation sends UCI stop. The child worker ignores it,
                    # so the UCI loop must fail closed after its 1.5 s deadline.
                    bridge.invalidate(token)
                    search_thread.join(timeout=6.0)

                    self.assertFalse(search_thread.is_alive(), "parent search did not return")
                    self.assertFalse(errors, errors)
                    self.assertEqual(len(output), 1)
                    self.assertEqual(output[0][0], token)
                    self.assertEqual(output[0][1], {})
                    self.assertEqual(output[0][2], "0000")

                    # These markers are written only after the child UCI loop
                    # handles SearchStopTimeout and returns from uci_loop.
                    self.assertTrue((root / "uci-loop-exited").exists())
                    fatal_log = (root / "uci-errors.log").read_text(encoding="utf-8")
                    self.assertIn("fatal UCI search stop timeout", fatal_log)

                    # The parent must prove the old process exited and join its
                    # stdout reader before clearing the old session references.
                    self.assertIsNotNone(old_process.poll())
                    self.assertFalse(old_reader.is_alive())
                    self.assertIsNone(bridge.session)
                    self.assertIsNone(bridge.process)
                    self.assertIsNone(bridge.reader_thread)

                    # A later request must start a distinct process with a
                    # distinct output queue and complete a real depth-1 search.
                    next_token = bridge._begin_request()
                    result = bridge._run_search(
                        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
                        1,
                        None,
                        1,
                        next_token,
                    )
                    new_session = bridge.session
                    self.assertIsNotNone(new_session)
                    self.assertEqual(result[0], next_token)
                    legal_moves = {
                        move_to_uci(move) for move in Position().legal_moves()
                    }
                    self.assertIn(result[2], legal_moves)
                    self.assertNotEqual(new_session["process_id"], old_process_id)
                    self.assertIsNot(new_session["process"], old_process)
                    self.assertIsNot(new_session["output_queue"], old_queue)
                    self.assertIsNone(new_session["process"].poll())
                finally:
                    bridge.close()
                    search_thread.join(timeout=1.0)
                    self.assertFalse(search_thread.is_alive())


if __name__ == "__main__":
    unittest.main()
