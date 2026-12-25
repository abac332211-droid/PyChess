"""Static regression checks for explicit benchmark authorization in CI workflows."""
from __future__ import annotations

import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
AUTH_GATE = "github.event_name == 'workflow_dispatch' && inputs.authorize_benchmarks == true"


def workflow_text(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def job_block(source: str, job_name: str) -> str:
    lines = source.splitlines()
    start = next(
        (index for index, line in enumerate(lines) if line == f"  {job_name}:"),
        None,
    )
    if start is None:
        raise AssertionError(f"Workflow job not found: {job_name}")
    end = len(lines)
    for index in range(start + 1, len(lines)):
        if re.match(r"^  [A-Za-z0-9_-]+:$", lines[index]):
            end = index
            break
    return "\n".join(lines[start:end])


def step_block(source: str, step_name: str) -> str:
    lines = source.splitlines()
    marker = f"- name: {step_name}"
    start = next(
        (index for index, line in enumerate(lines) if line.strip() == marker),
        None,
    )
    if start is None:
        raise AssertionError(f"Workflow step not found: {step_name}")
    end = len(lines)
    for index in range(start + 1, len(lines)):
        if re.match(r"^      - (?:name:|uses:)", lines[index]):
            end = index
            break
        if re.match(r"^  [A-Za-z0-9_-]+:$", lines[index]):
            end = index
            break
    return "\n".join(lines[start:end])


class BenchmarkAuthorizationWorkflowTests(unittest.TestCase):
    def assert_manual_authorization_input(self, source: str) -> None:
        dispatch = source.split("  workflow_dispatch:", 1)[1].split(
            "\npermissions:", 1
        )[0]
        self.assertIn("authorize_benchmarks:", dispatch)
        self.assertIn("type: boolean", dispatch)
        self.assertIn("default: false", dispatch)

    def assert_job_is_authorized(self, source: str, job_name: str) -> None:
        block = job_block(source, job_name)
        self.assertIn(AUTH_GATE, block, f"{job_name} is not gated by explicit dispatch")

    def test_educational_tt_and_see_are_manual_only(self) -> None:
        source = workflow_text("educational-arrows-mvp.yml")
        self.assert_manual_authorization_input(source)
        tt = step_block(source, "TT history benchmark (baseline or post-fix)")
        see = step_block(source, "SEE capture-ordering benchmark (Python 3.12 only)")
        self.assertIn(AUTH_GATE, tt)
        self.assertIn(AUTH_GATE, see)
        self.assertIn("python tools/benchmark_tt_history.py", tt)
        self.assertIn("python tools/benchmark_see_ordering.py", see)

    def test_engine_ab_requires_manual_authorization(self) -> None:
        source = workflow_text("engine-ab-benchmark.yml")
        self.assert_manual_authorization_input(source)
        self.assert_job_is_authorized(source, "benchmark")
        self.assertIn("python tools/benchmark_engine_ab.py", source)

        self.assertIn("  cancel-in-progress: false", source)
        self.assertNotIn("  cancel-in-progress: true", source)

    def test_opponent_calibration_jobs_require_manual_authorization(self) -> None:
        source = workflow_text("opponent-strength-calibration.yml")
        self.assert_manual_authorization_input(source)
        self.assert_job_is_authorized(source, "calibration")
        self.assert_job_is_authorized(source, "full-matrix")

    def test_opponent_tuning_jobs_require_manual_authorization(self) -> None:
        source = workflow_text("opponent-strength-tuning.yml")
        self.assert_manual_authorization_input(source)
        for job in (
            "level-2-exploration",
            "manual-exploration",
            "independent-confirmation",
        ):
            self.assert_job_is_authorized(source, job)

    def test_quiescence_and_full_search_jobs_require_manual_authorization(self) -> None:
        source = workflow_text("search-depth-benchmark.yml")
        self.assert_manual_authorization_input(source)
        for job in (
            "quiescence-microbenchmark",
            "quiescence-generation-ab",
            "full-search",
        ):
            self.assert_job_is_authorized(source, job)


    def test_search_depth_benchmark_cannot_cancel_running_measurements(self) -> None:
        source = workflow_text("search-depth-benchmark.yml")
        self.assertIn("  cancel-in-progress: false", source)
        self.assertNotIn("  cancel-in-progress: true", source)



if __name__ == "__main__":
    unittest.main()
