from __future__ import annotations

import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


class BenchmarkWorkflowGovernanceTests(unittest.TestCase):
    def test_ordinary_ci_workflows_have_no_manual_dispatch_entry(self):
        for relative in (
            ".github/workflows/educational-arrows-mvp.yml",
            ".github/workflows/search-depth-benchmark.yml",
        ):
            with self.subTest(workflow=relative):
                self.assertNotRegex(read(relative), r"(?m)^  workflow_dispatch:")

    def test_educational_functional_ci_is_kept_but_tt_and_see_are_disabled(self):
        text = read(".github/workflows/educational-arrows-mvp.yml")
        self.assertRegex(text, r"(?m)^  push:")
        self.assertRegex(text, r"(?m)^  pull_request:")
        self.assertIn("  validate:", text)
        self.assertIn("  browser-evidence:", text)

        tt = text.split("- name: TT history benchmark", 1)[1].split(
            "- name: Run unittest suite", 1
        )[0]
        see = text.split("- name: SEE capture-ordering benchmark", 1)[1].split(
            "- name: Run engine selftest", 1
        )[0]
        self.assertRegex(tt, r"(?m)^        if: false\b")
        self.assertRegex(see, r"(?m)^        if: false\b")

    def test_search_depth_functional_ci_is_kept_and_all_measurement_jobs_are_disabled(self):
        text = read(".github/workflows/search-depth-benchmark.yml")
        self.assertRegex(text, r"(?m)^  push:")
        self.assertRegex(text, r"(?m)^  pull_request:")
        self.assertIn("  functional:", text)
        self.assertIn('python-version: ["3.11", "3.12"]', text)

        for job in (
            "quiescence-microbenchmark",
            "quiescence-generation-ab",
            "full-search",
        ):
            with self.subTest(job=job):
                match = re.search(
                    rf"(?ms)^  {re.escape(job)}:\n(.*?)(?=^  [a-z0-9_-]+:\n|\Z)",
                    text,
                )
                self.assertIsNotNone(match)
                self.assertRegex(match.group(1), r"(?m)^    if: false\b")

    def test_legacy_engine_ab_and_opponent_tuning_workflows_are_removed(self):
        self.assertFalse((ROOT / ".github/workflows/engine-ab-benchmark.yml").exists())
        self.assertFalse((ROOT / ".github/workflows/opponent-strength-tuning.yml").exists())

    def test_single_manual_entry_is_main_only_and_defaults_to_deny(self):
        text = read(".github/workflows/authorized-performance-benchmarks.yml")
        self.assertRegex(text, r"(?ms)^on:\n  workflow_dispatch:")
        self.assertNotRegex(text, r"(?m)^  (?:push|pull_request):")
        self.assertIn("        default: DENY", text)
        self.assertIn("        default: NONE", text)
        self.assertIn(
            "if: ${{ github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main' && github.actor == github.repository_owner && github.triggering_actor == github.repository_owner && github.run_attempt == 1 && inputs.authorization == 'I_AUTHORIZE_PERFORMANCE_BENCHMARKS' && inputs.scope != 'NONE' }}",
            text,
        )
        self.assertIn("ref: ${{ github.sha }}", text)
        self.assertIn('test "$GITHUB_REF" = "refs/heads/main"', text)
        self.assertIn("benchmark_tt_history.py", text)
        self.assertIn("benchmark_see_ordering.py", text)
        self.assertIn("benchmark_quiescence_ab.py", text)
        self.assertIn("benchmark_quiescence_generation_ab.py", text)
        self.assertIn("benchmark_quiescence_full_search_ab.py", text)
        self.assertNotIn("tools/benchmark_engine_ab.py", text)
        self.assertNotIn("tools/benchmark_opponent_strength.py", text)

    def test_manual_measurements_require_a_separate_scope_choice(self):
        text = read(".github/workflows/authorized-performance-benchmarks.yml")
        self.assertIn("if: inputs.scope == 'TT_SEE'", text)
        self.assertIn("if: inputs.scope == 'SEARCH_DEPTH'", text)
        self.assertEqual(text.count("if: inputs.scope == 'TT_SEE'"), 2)
        self.assertEqual(text.count("if: inputs.scope == 'SEARCH_DEPTH'"), 4)


    def test_opponent_calibration_has_no_automatic_match_trigger(self):
        text = read(".github/workflows/opponent-strength-calibration.yml")
        events = text.split("on:", 1)[1].split("permissions:", 1)[0]

        self.assertRegex(events, r"(?m)^  workflow_dispatch:")
        self.assertNotRegex(events, r"(?m)^  (?:push|pull_request):")
        self.assertIn("        default: DENY", events)
        self.assertIn("        default: NONE", events)
        self.assertIn("I_AUTHORIZE_OPPONENT_CALIBRATION", events)
        self.assertIn("        required: true", events)
        self.assertIn("target_sha:", events)

    def test_every_opponent_calibration_match_job_is_authorized_and_sha_pinned(self):
        text = read(".github/workflows/opponent-strength-calibration.yml")
        expected_scopes = {
            "calibration": "SINGLE_PAIR",
            "full-matrix": "FULL_MATRIX",
        }
        for job, scope in expected_scopes.items():
            with self.subTest(job=job):
                match = re.search(
                    rf"(?ms)^  {re.escape(job)}:\n(.*?)(?=^  [a-z0-9_-]+:\n|\Z)",
                    text,
                )
                self.assertIsNotNone(match)
                block = match.group(1)
                gate = re.search(r"(?m)^    if: (.+)$", block)
                self.assertIsNotNone(gate)
                condition = gate.group(1)
                self.assertIn("github.event_name == 'workflow_dispatch'", condition)
                self.assertIn("github.ref == 'refs/heads/main'", condition)
                self.assertIn("inputs.authorization == 'I_AUTHORIZE_OPPONENT_CALIBRATION'", condition)
                self.assertIn("github.actor == github.repository_owner", condition)
                self.assertIn("github.triggering_actor == github.repository_owner", condition)
                self.assertIn("github.run_attempt == 1", condition)
                self.assertIn(f"inputs.scope == '{scope}'", condition)
                self.assertIn("inputs.target_sha == github.sha", condition)
                self.assertIn("ref: ${{ inputs.target_sha }}", block)
                self.assertIn('test "$GITHUB_REF" = "refs/heads/main"', block)
                self.assertIn('test "$TARGET_SHA" = "$GITHUB_SHA"', block)
                self.assertIn('test "$(git rev-parse HEAD)" = "$TARGET_SHA"', block)
                self.assertRegex(block, r"python tools/benchmark_opponent_strength\.py")

        self.assertEqual(text.count("python tools/benchmark_opponent_strength.py"), 2)


if __name__ == "__main__":
    unittest.main()
