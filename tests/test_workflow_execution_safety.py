"""Static guardrails for CI execution safety.

These checks intentionally fail closed: performance/match jobs remain disabled
until repository Environment protections have been independently verified.
"""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"


def read_workflow(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def job_block(source: str, job_name: str) -> str:
    match = re.search(rf"(?m)^  {re.escape(job_name)}:\n", source)
    if match is None:
        raise AssertionError(f"Missing workflow job: {job_name}")
    tail = source[match.end():]
    end = re.search(r"(?m)^  [A-Za-z0-9_-]+:\n", tail)
    return tail[:end.start()] if end else tail


def top_level_events(source: str) -> str:
    match = re.search(r"(?ms)^on:\n(.*?)(?=^[A-Za-z][A-Za-z0-9_-]*:\s*$)", source)
    if match is None:
        raise AssertionError("Could not locate top-level workflow event block")
    return match.group(1)


class WorkflowExecutionSafetyTests(unittest.TestCase):
    def assert_job_locked(self, workflow: str, job: str) -> None:
        block = job_block(read_workflow(workflow), job)
        self.assertRegex(block, r"(?m)^    if:\s*false\b")

    def test_real_match_workflows_have_no_push_trigger(self):
        for workflow in (
            "engine-ab-benchmark.yml",
            "opponent-strength-calibration.yml",
            "opponent-strength-tuning.yml",
        ):
            with self.subTest(workflow=workflow):
                self.assertNotRegex(top_level_events(read_workflow(workflow)), r"(?m)^  push:")

    def test_real_match_jobs_are_fail_closed(self):
        self.assert_job_locked("engine-ab-benchmark.yml", "benchmark")
        self.assert_job_locked("opponent-strength-calibration.yml", "calibration")
        self.assert_job_locked("opponent-strength-calibration.yml", "full-matrix")
        for job in ("level-2-exploration", "manual-exploration", "independent-confirmation"):
            self.assert_job_locked("opponent-strength-tuning.yml", job)

    def test_search_depth_functional_job_remains_active_and_benchmarks_are_locked(self):
        source = read_workflow("search-depth-benchmark.yml")
        functional = job_block(source, "functional")
        self.assertNotRegex(functional, r"(?m)^    if:\s*false\b")
        self.assertIn("python -m unittest discover -v", functional)
        for job in ("quiescence-microbenchmark", "quiescence-generation-ab", "full-search"):
            self.assert_job_locked("search-depth-benchmark.yml", job)

    def test_educational_unit_tests_remain_and_measurement_steps_are_locked(self):
        source = read_workflow("educational-arrows-mvp.yml")
        self.assertIn("run: python -m unittest discover -v", source)
        for marker in (
            "      - name: TT history benchmark (baseline or post-fix)",
            "      - name: SEE capture-ordering benchmark (Python 3.12 only)",
        ):
            start = source.index(marker)
            next_step = source.find("\n      - name:", start + len(marker))
            tail = source[start:next_step if next_step >= 0 else len(source)]
            self.assertRegex(tail, r"(?m)^        if:\s*false\b")

    def test_mock_uci_lifecycle_coverage_is_retained(self):
        workflow = read_workflow("engine-bridge-lifecycle.yml")
        self.assertIn("test_engine_bridge*.py", workflow)
        self.assertIn("python -m unittest discover -s tests -v", workflow)
        self.assertIn("MockUCI", (ROOT / "tests" / "test_engine_bridge.py").read_text(encoding="utf-8"))
        self.assertIn("MockUCI", (ROOT / "tests" / "test_engine_bridge_lifecycle.py").read_text(encoding="utf-8"))

    def test_no_indirect_reusable_workflow_dispatch_surface_is_introduced(self):
        for path in sorted(WORKFLOWS.glob("*.yml")):
            source = path.read_text(encoding="utf-8")
            with self.subTest(workflow=path.name):
                self.assertNotRegex(source, r"(?m)^  (workflow_call|workflow_run|repository_dispatch):")
                self.assertNotIn("uses: ./.github/actions/", source)


if __name__ == "__main__":
    unittest.main()
