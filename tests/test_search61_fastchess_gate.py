from __future__ import annotations

import ast
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from tools.search61_fastchess_gate import FastchessGateError, _freeze_fastchess_config, launch_fastchess


class FastchessGateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.lock = self.root / "global.lock"
        self.env = patch.dict(os.environ, {
            "SEARCH61_FASTCHESS_LOCK_PATH": str(self.lock),
            "GITHUB_RUN_ID": "991100",
            "GITHUB_RUN_ATTEMPT": "1",
            "GITHUB_REPOSITORY": "test/PyChess",
            "GITHUB_WORKFLOW": "gate-unit-test",
        }, clear=False)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def _launch(self, output_dir, seconds=0.05, operation_id=None):
        return launch_fastchess(
            [sys.executable, "-c", f"import time; time.sleep({seconds})"],
            cwd=self.root,
            output_dir=output_dir,
            operation_id=operation_id or f'gate-test:{Path(output_dir).resolve()}',
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
            env=dict(os.environ),
        )

    def test_lock_is_released_after_successful_process_exit(self):
        output = self.root / "first"
        output.mkdir()
        with self._launch(output) as process:
            self.assertEqual(process.wait(timeout=5), 0)
        output2 = self.root / "second"
        output2.mkdir()
        with self._launch(output2) as process:
            self.assertEqual(process.wait(timeout=5), 0)

    def test_concurrent_launcher_is_rejected_even_for_a_different_output_dir(self):
        first = self.root / "first"
        second = self.root / "second"
        first.mkdir()
        second.mkdir()
        with self._launch(first, seconds=2) as process:
            self.assertIsNone(process.poll())
            with self.assertRaises(FastchessGateError):
                with self._launch(second, seconds=0.01):
                    self.fail("second process should not start")
            process.terminate()
            process.wait(timeout=5)

    def test_spawn_failure_releases_lock_and_removes_one_shot_claim(self):
        output = self.root / "spawn-failure"
        output.mkdir()
        with self.assertRaises(FileNotFoundError):
            with launch_fastchess(
                [str(self.root / "missing-fastchess-binary")],
                cwd=self.root,
                output_dir=output,
                operation_id=f"gate-test:spawn-failure:{self.root.resolve()}",
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
                env=dict(os.environ),
            ):
                self.fail("non-existent executable must not start")
        # The failed spawn must release the lock and remove its unconsumed claim.
        with self._launch(output) as process:
            self.assertEqual(process.wait(timeout=5), 0)

    def test_same_run_and_output_directory_is_one_shot(self):
        output = self.root / "once"
        output.mkdir()
        with self._launch(output) as process:
            self.assertEqual(process.wait(timeout=5), 0)
        with self.assertRaises(FastchessGateError):
            with self._launch(output):
                self.fail("duplicate run/output claim should not start")

    def test_same_operation_id_is_rejected_across_output_paths_and_run_ids(self):
        first = self.root / "first-operation-dir"
        second = self.root / "second-operation-dir"
        first.mkdir()
        second.mkdir()
        stable_id = f"search61:{self.root.resolve()}:exp-1:batch-0001"
        with self._launch(first, operation_id=stable_id) as process:
            self.assertEqual(process.wait(timeout=5), 0)
        with patch.dict(os.environ, {"GITHUB_RUN_ID": "991101"}):
            with self.assertRaises(FastchessGateError):
                with self._launch(second, operation_id=stable_id):
                    self.fail("same stable operation must be rejected even with a new Run ID/output path")
    def test_new_stable_operation_id_allows_an_authorized_next_batch(self):
        first = self.root / "batch-one"
        second = self.root / "batch-two"
        first.mkdir()
        second.mkdir()
        first_id = f"search61:{self.root.resolve()}:exp-1:batch-0001"
        second_id = f"search61:{self.root.resolve()}:exp-1:batch-0002"
        with self._launch(first, operation_id=first_id) as process:
            self.assertEqual(process.wait(timeout=5), 0)
        with self._launch(second, operation_id=second_id) as process:
            self.assertEqual(process.wait(timeout=5), 0)
    def test_symlink_in_parent_path_is_rejected(self):
        real_parent = self.root / "real-parent"
        real_parent.mkdir()
        link_parent = self.root / "linked-parent"
        link_parent.symlink_to(real_parent, target_is_directory=True)
        with patch.dict(os.environ, {
            "SEARCH61_FASTCHESS_LOCK_PATH": str(link_parent / "global.lock")
        }):
            output = self.root / "symlink-parent-output"
            output.mkdir()
            with self.assertRaises(FastchessGateError):
                with self._launch(output, operation_id=f"symlink-parent:{self.root.resolve()}"):
                    self.fail("symlink in parent component must be rejected")

    def test_github_rerun_attempt_is_rejected_before_spawn(self):
        output = self.root / "rerun"
        output.mkdir()
        with patch.dict(os.environ, {"GITHUB_RUN_ATTEMPT": "2"}):
            with self.assertRaises(FastchessGateError):
                with self._launch(output):
                    self.fail("rerun attempt must fail closed")

    def test_symlink_global_lock_is_rejected(self):
        target = self.root / "target"
        target.write_text("not a lock")
        self.lock.symlink_to(target)
        output = self.root / "symlink"
        output.mkdir()
        with self.assertRaises((FastchessGateError, OSError)):
            with self._launch(output):
                self.fail("symlink lock must fail closed")


    def test_child_keeps_global_lock_after_orchestrator_crashes(self):
        output = self.root / "crash-parent-output"
        output.mkdir()
        child_pid_file = self.root / "child.pid"
        root = str(Path.cwd())
        operation_id = f"gate-test:orphan-child:{self.root.resolve()}"
        script = (
            "import os,sys,subprocess\n"
            "from pathlib import Path\n"
            "from tools.search61_fastchess_gate import launch_fastchess\n"
            f"root=Path({root!r})\n"
            f"out=Path({str(output)!r})\n"
            f"pidfile=Path({str(child_pid_file)!r})\n"
            "with launch_fastchess([sys.executable,'-c','import time; time.sleep(1.5)'], "
            f"cwd=root, output_dir=out, operation_id={operation_id!r}, stdout=subprocess.DEVNULL, "
            "stderr=subprocess.DEVNULL, text=True, env=dict(os.environ)) as child:\n"
            "    pidfile.write_text(str(child.pid))\n"
            "    os._exit(0)\n"
        )
        parent = subprocess.run(
            [sys.executable, "-c", script],
            cwd=root,
            env=dict(os.environ),
            timeout=5,
            check=False,
        )
        self.assertEqual(parent.returncode, 0)
        child_pid = int(child_pid_file.read_text())
        different_output = self.root / "after-crash-output"
        different_output.mkdir()
        with self.assertRaises(FastchessGateError):
            with self._launch(different_output, seconds=0.01):
                self.fail("orphan child must retain the inherited global lock")
        deadline = time.monotonic() + 6
        launched = False
        while time.monotonic() < deadline:
            try:
                with self._launch(different_output, seconds=0.01) as process:
                    self.assertEqual(process.wait(timeout=5), 0)
                launched = True
                break
            except FastchessGateError:
                time.sleep(0.05)
        self.assertTrue(launched, f"global lock was not released after child {child_pid} exited")

    def test_every_search61_workflow_uses_one_shared_non_cancelling_group(self):
        workflow_paths = (
            Path(".github/workflows/engine-ab-benchmark.yml"),
            Path(".github/workflows/search-61-fixed-time-producer.yml"),
            Path(".github/workflows/search-61-fixed-time-consumer.yml"),
            Path(".github/workflows/search-61-multibatch.yml"),
            Path(".github/workflows/search-61-resume-producer.yml"),
            Path(".github/workflows/search-61-resume-consumer.yml"),
            Path(".github/workflows/search-61-resume-validation.yml"),
            Path(".github/workflows/search-61-strength-ab.yml"),
        )
        for path in workflow_paths:
            content = path.read_text(encoding="utf-8")
            self.assertIn("group: pychess-search61-fastchess-global", content, str(path))
            self.assertIn("cancel-in-progress: false", content, str(path))
            self.assertIn("queue: max", content, str(path))

    def test_only_central_gate_contains_direct_popen_for_fastchess(self):
        for path in Path("tools").rglob("*.py"):
            content = path.read_text(encoding="utf-8")
            if "fastchess" not in content.lower() or path.name == "search61_fastchess_gate.py":
                continue
            tree = ast.parse(content)
            calls = [
                node for node in ast.walk(tree)
                if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "Popen"
            ]
            self.assertEqual(calls, [], str(path))

    def test_launchers_supply_stable_operation_ids(self):
        paths = (
            Path("tools/benchmark_engine_ab.py"),
            Path("tools/search61_resume_runner.py"),
            Path("tools/search61_crash_window_probe.py"),
        )
        for path in paths:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            calls = [
                node for node in ast.walk(tree)
                if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "launch_fastchess"
            ]
            if path.name == "benchmark_engine_ab.py":
                self.assertTrue(calls)
                self.assertTrue(all(any(k.arg == "operation_id" for k in call.keywords) for call in calls))
            elif path.name == "search61_resume_runner.py":
                self.assertTrue(calls)
                self.assertTrue(all(any(k.arg == "operation_id" for k in call.keywords) for call in calls))
            else:
                self.assertTrue(calls)
                self.assertTrue(all(any(k.arg == "operation_id" for k in call.keywords) for call in calls))

    def test_fixed_time_runner_uses_stable_operation_identity(self):
        tree = ast.parse(Path("tools/search61_fixed_time_runner.py").read_text(encoding="utf-8"))
        calls = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "run_fastchess"
        ]
        self.assertTrue(calls)
        self.assertTrue(all(any(k.arg == "operation_id" for k in call.keywords) for call in calls))


    def test_final_resource_policy_rejects_mixed_config_before_spawning(self):
        config = {
            "engines": [
                {
                    "name": "PyChess-candidate",
                    "limit": {"nodes": 100000, "plies": 0},
                    "options": [["Hash", "32"], ["OwnBook", "false"], ["Threads", "1"]],
                },
                {
                    "name": "PyChess-baseline",
                    "limit": {"nodes": 100000, "plies": 0, "tc": {"time": 10000, "increment": 1000}},
                    "options": [["Hash", "32"], ["OwnBook", "false"], ["Threads", "1"]],
                },
            ],
            "concurrency": 1,
        }
        config_path = self.root / "config.input.json"
        import json
        config_path.write_text(json.dumps(config), encoding="utf-8")
        output = self.root / "final-resource-policy"
        output.mkdir()
        with self.assertRaisesRegex(FastchessGateError, "Final Fastchess resource policy"):
            with launch_fastchess(
                ["fastchess", "-config", f"file={config_path}"],
                cwd=self.root, output_dir=output,
                operation_id="gate-test:invalid-resource-config",
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                env=dict(os.environ),
            ):
                self.fail("mixed final config must be rejected before Popen")



    def test_real_fastchess_path_fails_closed_before_popen_without_durable_service(self):
        output = self.root / "real-fastchess-denied"
        output.mkdir()
        command = [
            "fastchess",
            "-engine", "cmd=python", "args=engine.py", "dir=candidate",
            "name=PyChess-candidate", "nodes=100000",
            "-engine", "cmd=python", "args=engine.py", "dir=baseline",
            "name=PyChess-baseline", "nodes=100000",
            "-each", "option.Hash=32", "option.OwnBook=false",
            "option.Threads=1", "-concurrency", "1",
        ]
        with patch.dict(os.environ, {
            "SEARCH61_CLAIM_API_URL": "",
            "SEARCH61_CLAIM_API_TOKEN": "",
            "GITHUB_SHA": "a" * 40,
        }, clear=False):
            with patch("tools.search61_fastchess_gate.subprocess.Popen") as popen:
                with self.assertRaisesRegex(FastchessGateError, "Durable SEARCH-61 claim denied"):
                    with launch_fastchess(
                        command, cwd=self.root, output_dir=output,
                        operation_id="search61:" + ("e" * 64) + ":batch-1",
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        env=dict(os.environ),
                    ):
                        self.fail("Durable claim service is mandatory")
                popen.assert_not_called()


    def test_fastchess_alias_cli_requires_durable_claim_before_popen(self):
        output = self.root / "alias-fastchess-denied"
        output.mkdir()
        command = [
            "fc-wrapper",
            "-engine", "cmd=python", "args=engine.py", "dir=candidate",
            "name=PyChess-candidate", "nodes=100000",
            "-engine", "cmd=python", "args=engine.py", "dir=baseline",
            "name=PyChess-baseline", "nodes=100000",
            "-each", "option.Hash=32", "option.OwnBook=false",
            "option.Threads=1", "-concurrency", "1",
        ]
        with patch.dict(os.environ, {
            "SEARCH61_CLAIM_API_URL": "",
            "SEARCH61_CLAIM_API_TOKEN": "",
            "GITHUB_SHA": "a" * 40,
        }, clear=False):
            with patch("tools.search61_fastchess_gate.subprocess.Popen") as popen:
                with self.assertRaisesRegex(FastchessGateError, "Durable SEARCH-61 claim denied"):
                    with launch_fastchess(
                        command, cwd=self.root, output_dir=output,
                        operation_id="search61:" + ("e" * 64) + ":batch-alias",
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        env=dict(os.environ),
                    ):
                        self.fail("Fastchess CLI alias must not bypass durable Claims")
                popen.assert_not_called()

    def test_config_snapshot_remains_unchanged_after_source_file_mutation(self):
        import json
        from tools.search61_resource_policy import FIXED_NODES_PER_MOVE
        config = {
            "engines": [
                {
                    "name": name,
                    "limit": {"nodes": FIXED_NODES_PER_MOVE, "plies": 0},
                    "options": [["Hash", "32"], ["OwnBook", "false"], ["Threads", "1"]],
                }
                for name in ("PyChess-candidate", "PyChess-baseline")
            ],
            "concurrency": 1,
        }
        source = self.root / "mutable-config.json"
        source.write_text(json.dumps(config), encoding="utf-8")
        command = [
            "fastchess", "-config", f"file={source}",
            "-events", "file=events.ndjson", "info=true", "interval=250", "-strict",
        ]
        frozen, snapshot_dir, digest = _freeze_fastchess_config(command, self.root)
        try:
            snapshot_arg = frozen[frozen.index("-config") + 1]
            snapshot = Path(snapshot_arg[5:])
            original = source.read_bytes()
            self.assertEqual(snapshot.read_bytes(), original)
            source.write_text("{}", encoding="utf-8")
            self.assertEqual(snapshot.read_bytes(), original)
            self.assertEqual(len(digest), 64)
            self.assertEqual(snapshot.stat().st_mode & 0o777, 0o400)
        finally:
            import shutil
            if snapshot_dir is not None:
                shutil.rmtree(snapshot_dir, ignore_errors=True)


    def test_launchers_have_no_direct_popen_calls(self):
        paths = (
            Path("tools/benchmark_engine_ab.py"),
            Path("tools/search61_resume_runner.py"),
            Path("tools/search61_crash_window_probe.py"),
        )
        for path in paths:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            popen_calls = [
                node for node in ast.walk(tree)
                if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "Popen"
            ]
            self.assertEqual(popen_calls, [], str(path))


if __name__ == "__main__":
    unittest.main()
