"""Static CI safety contract.

PR/Push validation may retain functional tests and local-UCI integration. No match
runner, external Stockfish/Fastchess invocation, or performance measurement may
execute until separately authorized.
"""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"

RISK_PATTERNS = (
    r"tools/benchmark_[A-Za-z0-9_-]+\.py",
    r"tools/run_engine_match_baseline\.py",
    r"\bmatch_runner\.py\b",
    r"\brun_suite\.py\b",
    r"\bstockfish(?:\.exe)?\b",
    r"\bfastchess(?:\.exe)?\b",
    r"from\s+tools\.benchmark_opponent_tuning\s+import\s+run_experiment",
    r"\brun_experiment\s*\(",
    r"\brun_calibration\s*\(",
    r"--fastchess\b",
    r"--stockfish\b",
    r"fastchess-linux-x86-64",
    r"stockfish-linux-x86-64",
    r"github\.com/official-stockfish/Stockfish/releases",
    r"git\s+push\s+origin\b",
)


def event_block(source):
    lines = source.splitlines()
    start = next((i for i, line in enumerate(lines) if line == "on:"), None)
    if start is None:
        raise AssertionError("Could not locate top-level workflow event block")
    end = start + 1
    while end < len(lines):
        line = lines[end]
        if line and not line[0].isspace() and not line.startswith("#"):
            break
        end += 1
    return "\n".join(lines[start + 1:end])


def step_blocks(job_source):
    marks = list(re.finditer(r"(?m)^      - ", job_source))
    for index, mark in enumerate(marks):
        end = marks[index + 1].start() if index + 1 < len(marks) else len(job_source)
        yield job_source[mark.start():end]


def job_blocks(source):
    jobs = re.search(r"(?m)^jobs:\s*$", source)
    if jobs is None:
        return
    tail = source[jobs.end():]
    marks = list(re.finditer(r"(?m)^  ([A-Za-z0-9_-]+):\s*$", tail))
    for index, mark in enumerate(marks):
        end = marks[index + 1].start() if index + 1 < len(marks) else len(tail)
        yield mark.group(1), tail[mark.start():end]


def is_job_locked(block):
    return re.search(r"(?m)^    if:\s*false\b", block) is not None


def is_step_locked(block):
    return re.search(r"(?m)^        if:\s*false\b", block) is not None


class WorkflowExecutionSafetyTests(unittest.TestCase):
    def test_all_sensitive_workflow_steps_fail_closed(self):
        paths = list(WORKFLOWS.glob("*.yml")) + list(WORKFLOWS.glob("*.yaml"))
        for path in sorted(paths):
            source = path.read_text(encoding="utf-8")
            with self.subTest(workflow=path.name):
                for job_name, job in job_blocks(source) or ():
                    if is_job_locked(job):
                        continue
                    for step in step_blocks(job):
                        if any(re.search(pattern, step, re.IGNORECASE) for pattern in RISK_PATTERNS):
                            self.assertTrue(
                                is_step_locked(step),
                                f"{path.name}:{job_name} contains a sensitive command in an unlocked step",
                            )

    def test_real_match_workflows_do_not_run_from_push(self):
        for name in (
            "engine-ab-benchmark.yml",
            "opponent-strength-calibration.yml",
            "opponent-strength-tuning.yml",
        ):
            path = WORKFLOWS / name
            if path.exists():
                with self.subTest(workflow=name):
                    self.assertNotRegex(event_block(path.read_text(encoding="utf-8")), r"(?m)^  push:")

    def test_disabled_match_workflows_are_noop_pull_request_checks(self):
        for name in (
            "engine-ab-benchmark.yml",
            "opponent-strength-calibration.yml",
            "opponent-strength-tuning.yml",
        ):
            path = WORKFLOWS / name
            if not path.exists():
                continue
            source = path.read_text(encoding="utf-8")
            with self.subTest(workflow=name):
                events = event_block(source)
                self.assertRegex(events, r"(?m)^  pull_request:")
                self.assertNotRegex(events, r"(?m)^  (push|workflow_dispatch):")
                jobs = list(job_blocks(source) or ())
                self.assertTrue(jobs, "Disabled benchmark workflow must retain an explicit job definition")
                for job_name, job in jobs:
                    self.assertTrue(
                        is_job_locked(job),
                        f"{name}:{job_name} must remain disabled at job level",
                    )

    def test_sensitive_workflows_are_not_manually_dispatchable(self):
        for path in sorted(WORKFLOWS.glob("*.yml")) + sorted(WORKFLOWS.glob("*.yaml")):
            source = path.read_text(encoding="utf-8")
            if any(re.search(pattern, source, re.IGNORECASE) for pattern in RISK_PATTERNS):
                with self.subTest(workflow=path.name):
                    self.assertNotRegex(
                        event_block(source),
                        r"(?m)^  workflow_dispatch:",
                        "Sensitive workflow must not be manually dispatchable before protected-environment approval.",
                    )

    def test_search_depth_functional_validation_remains_enabled(self):
        path = WORKFLOWS / "search-depth-benchmark.yml"
        if not path.exists():
            return
        source = path.read_text(encoding="utf-8")
        found = False
        for name, job in job_blocks(source) or ():
            if name == "functional":
                found = True
                self.assertFalse(is_job_locked(job))
                self.assertIn("python -m unittest discover -v", job)
        self.assertTrue(found, "Search-depth workflow lost its functional test job")

    def test_educational_functional_and_browser_integration_remain_enabled(self):
        path = WORKFLOWS / "educational-arrows-mvp.yml"
        if not path.exists():
            return
        source = path.read_text(encoding="utf-8")
        for name, job in job_blocks(source) or ():
            if name in ("validate", "browser-evidence", "validate-and-capture"):
                self.assertFalse(is_job_locked(job), f"{name} must retain functional validation")
        self.assertIn("python -m unittest discover -v", source)
        self.assertIn("capture_mvp.py", source)

    def test_mock_uci_lifecycle_coverage_is_retained(self):
        for name in ("test_engine_bridge.py", "test_engine_bridge_lifecycle.py"):
            path = ROOT / "tests" / name
            if path.exists():
                self.assertIn("MockUCI", path.read_text(encoding="utf-8"))

    def test_enabled_workflow_helper_scripts_have_no_external_match_paths(self):
        # These are the helper scripts reachable from enabled workflow steps.
        # Benchmark scripts are deliberately excluded because their invoking
        # workflow steps/jobs must remain fail-closed until explicit approval.
        helper_paths = (
            ROOT / "tools" / "capture_mvp.py",
            ROOT / "tools" / "ci_pr_provenance.py",
            ROOT / "tools" / "check_android_apk_16kb.py",
            ROOT / ".github" / "scripts" / "run-android-instrumentation.sh",
            ROOT / ".github" / "scripts" / "adb",
        )
        for path in helper_paths:
            with self.subTest(helper=path.relative_to(ROOT).as_posix()):
                self.assertTrue(path.is_file(), "Enabled workflow helper script is missing")
                source = path.read_text(encoding="utf-8")
                for pattern in RISK_PATTERNS:
                    self.assertNotRegex(
                        source,
                        pattern,
                        "Enabled workflow helper script contains a benchmark or external match path",
                    )

    def test_no_unreviewed_match_runner_or_suite_entrypoints_exist(self):
        for name in ("match_runner.py", "run_suite.py"):
            with self.subTest(entrypoint=name):
                self.assertEqual(
                    list(ROOT.rglob(name)),
                    [],
                    f"Unexpected {name} entrypoint requires a separate execution-path review",
                )

    def test_no_unreviewed_reusable_workflow_or_event_dispatch_surface(self):
        for path in sorted(list(WORKFLOWS.glob("*.yml")) + list(WORKFLOWS.glob("*.yaml"))):
            source = path.read_text(encoding="utf-8")
            with self.subTest(workflow=path.name):
                self.assertNotRegex(source, r"(?m)^  (workflow_call|workflow_run|repository_dispatch):")
                self.assertNotRegex(
                    source,
                    r"(?m)^\s+uses:\s*(?:\./\.github/(?:actions|workflows)/|[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/.github/workflows/)",
                )


if __name__ == "__main__":
    unittest.main()
