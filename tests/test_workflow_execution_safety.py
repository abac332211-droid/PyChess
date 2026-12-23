"""Static CI guardrails: PR/Push may run deterministic checks and Fake UCI only."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"


def read_workflow(name):
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def top_level_events(source):
    match = re.search(
        r"^on:\n(.*?)(?=^[A-Za-z][A-Za-z0-9_-]*:\s*$)",
        source,
        flags=re.MULTILINE | re.DOTALL,
    )
    if match is None:
        raise AssertionError("Could not locate top-level workflow event block")
    return match.group(1)


def job_block(source, job_name):
    jobs_match = re.search(r"(?m)^jobs:\s*$", source)
    if jobs_match is None:
        raise AssertionError("Could not locate jobs block")
    tail = source[jobs_match.end():]
    match = re.search(rf"(?m)^  {re.escape(job_name)}:\s*$", tail)
    if match is None:
        raise AssertionError(f"Missing workflow job: {job_name}")
    rest = tail[match.end():]
    end = re.search(r"(?m)^  [A-Za-z0-9_-]+:\s*$", rest)
    return rest[:end.start()] if end else rest


def assert_job_locked(test, workflow, job):
    test.assertRegex(job_block(read_workflow(workflow), job), r"(?m)^    if:\s*false\b")


def step_block(source, step_name):
    marker = f"      - name: {step_name}"
    start = source.find(marker)
    if start < 0:
        raise AssertionError(f"Missing workflow step: {step_name}")
    rest = source[start + len(marker):]
    end = re.search(r"(?m)^      - name:|^  [A-Za-z0-9_-]+:\s*$", rest)
    return rest[:end.start()] if end else rest


class WorkflowExecutionSafetyTests(unittest.TestCase):
    def test_real_match_workflows_have_no_push_trigger_and_are_locked(self):
        cases = (
            ("engine-ab-benchmark.yml", ("benchmark",)),
            ("opponent-strength-calibration.yml", ("calibration", "full-matrix")),
            ("opponent-strength-tuning.yml", (
                "level-2-exploration", "manual-exploration",
                "independent-confirmation",
            )),
        )
        for workflow, jobs in cases:
            with self.subTest(workflow=workflow):
                self.assertNotRegex(top_level_events(read_workflow(workflow)), r"(?m)^  (push|pull_request):")
                for job in jobs:
                    assert_job_locked(self, workflow, job)

    def test_search_depth_keeps_functional_tests_and_locks_measurements(self):
        workflow = "search-depth-benchmark.yml"
        functional = job_block(read_workflow(workflow), "functional")
        self.assertNotRegex(functional, r"(?m)^    if:\s*false\b")
        self.assertIn("python -m unittest discover -v", functional)
        for job in ("quiescence-microbenchmark", "quiescence-generation-ab", "full-search"):
            assert_job_locked(self, workflow, job)

    def test_educational_validation_remains_but_real_uci_and_measurements_are_locked(self):
        workflow = "educational-arrows-mvp.yml"
        source = read_workflow(workflow)
        validate = job_block(source, "validate")
        self.assertNotRegex(validate, r"(?m)^    if:\s*false\b")
        self.assertIn("python -m unittest discover -v", validate)
        for step in (
            "TT history benchmark (baseline or post-fix)",
            "SEE capture-ordering benchmark (Python 3.12 only)",
        ):
            self.assertRegex(step_block(source, step), r"(?m)^\s+if:\s*false\b")
        assert_job_locked(self, workflow, "browser-evidence")

    def test_stockfish_workflow_is_pr_inert_and_job_remains_locked(self):
        path = WORKFLOWS / "stockfish-level-benchmark.yml"
        if not path.exists():
            return
        source = path.read_text(encoding="utf-8")
        self.assertNotRegex(top_level_events(source), r"(?m)^  pull_request:")
        assert_job_locked(self, "stockfish-level-benchmark.yml", "benchmark")

    def test_fake_uci_lifecycle_tests_are_retained(self):
        self.assertIn("MockUCI", (ROOT / "tests" / "test_engine_bridge.py").read_text(encoding="utf-8"))
        self.assertIn("MockUCI", (ROOT / "tests" / "test_engine_bridge_lifecycle.py").read_text(encoding="utf-8"))

    def test_no_unreviewed_reusable_or_indirect_workflow_dispatch_surface(self):
        paths = list(WORKFLOWS.glob("*.yml")) + list(WORKFLOWS.glob("*.yaml"))
        for path in sorted(paths):
            source = path.read_text(encoding="utf-8")
            with self.subTest(workflow=path.name):
                self.assertNotRegex(source, r"(?m)^  (workflow_call|workflow_run|repository_dispatch):")
                self.assertNotRegex(
                    source,
                    r"(?m)^\s+uses:\s*(?:\./\.github/(?:actions|workflows)/|[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/.github/workflows/)",
                )


if __name__ == "__main__":
    unittest.main()
