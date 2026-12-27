from __future__ import annotations

import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
EXECUTION_GATES = {
    ".github/workflows/engine-ab-benchmark.yml": ("benchmark", "authorize_execution", "I_AUTHORIZE_ENGINE_AB_MATCHES"),
    ".github/workflows/search-61-fixed-time-consumer.yml": ("consume", "authorize_execution", "I_AUTHORIZE_ONE_SEARCH61_OPERATION"),
    ".github/workflows/search-61-fixed-time-producer.yml": ("produce", "authorize_execution", "I_AUTHORIZE_ONE_SEARCH61_OPERATION"),
    ".github/workflows/search-61-multibatch.yml": ("continue", "authorize_execution", "I_AUTHORIZE_ONE_SEARCH61_OPERATION"),
    ".github/workflows/search-61-resume-consumer.yml": ("consume", "authorize_execution", "I_AUTHORIZE_ONE_SEARCH61_OPERATION"),
    ".github/workflows/search-61-resume-producer.yml": ("produce", "authorize_execution", "I_AUTHORIZE_ONE_SEARCH61_OPERATION"),
    ".github/workflows/search-61-strength-ab.yml": ("strength-ab", "authorize_strength_tournament", "I_AUTHORIZE_SEARCH61_STRENGTH_TOURNAMENT"),
}
ALL_WORKFLOWS = tuple(EXECUTION_GATES) + (
    ".github/workflows/search-61-resume-validation.yml",
)


class Search61WorkflowGovernanceTests(unittest.TestCase):
    def test_all_eight_keep_one_non_cancelling_concurrency_group(self):
        for relative in ALL_WORKFLOWS:
            with self.subTest(workflow=relative):
                text = (ROOT / relative).read_text(encoding="utf-8")
                self.assertIn("group: pychess-search61-fastchess-global", text)
                self.assertIn("cancel-in-progress: false", text)
                self.assertIn("queue: max", text)

    def test_all_execution_workflows_are_dispatch_only_and_require_exact_ack(self):
        for relative, (job, input_name, token) in EXECUTION_GATES.items():
            with self.subTest(workflow=relative):
                text = (ROOT / relative).read_text(encoding="utf-8")
                self.assertRegex(text, r"(?m)^on:\n  workflow_dispatch:")
                self.assertNotRegex(text, r"(?m)^  (?:push|pull_request):")
                self.assertIn(f"      {input_name}:", text)
                self.assertIn(f"          - {token}", text)
                guard = f"if: ${{{{ false && github.event_name == 'workflow_dispatch' && inputs.{input_name} == '{token}' }}}}"
                self.assertIn(guard, text)
                self.assertRegex(text, rf"(?m)^  {re.escape(job)}:\n    if: .*{re.escape(input_name)}")

    def test_trigger_file_changes_cannot_authorize_execution(self):
        for relative in EXECUTION_GATES:
            with self.subTest(workflow=relative):
                text = (ROOT / relative).read_text(encoding="utf-8")
                self.assertNotRegex(text, r"(?m)^  push:")

    def test_validation_keeps_safe_ci_but_smoke_needs_distinct_ack(self):
        text = (ROOT / ".github/workflows/search-61-resume-validation.yml").read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^  push:")
        self.assertRegex(text, r"(?m)^  pull_request:")
        self.assertIn("  resume-unit:", text)
        self.assertIn("  artifact-checkpoint:", text)
        self.assertIn("  artifact-restore:", text)
        self.assertIn("      authorize_strict_smoke:", text)
        self.assertIn("          - I_AUTHORIZE_STRICT_SMOKE", text)
        self.assertIn(
            "if: ${{ false && github.event_name == 'workflow_dispatch' && inputs.authorize_strict_smoke == 'I_AUTHORIZE_STRICT_SMOKE' }}",
            text,
        )

    def test_non_search61_performance_workflows_do_not_benchmark_on_push_or_pr(self):
        educational = (ROOT / ".github/workflows/educational-arrows-mvp.yml").read_text(encoding="utf-8")
        self.assertIn(
            "if: github.event_name == 'workflow_dispatch' && inputs.authorize_performance_benchmarks == 'I_AUTHORIZE_MVP_PERFORMANCE_BENCHMARKS'",
            educational,
        )
        self.assertIn("        default: DENY", educational)
        see_block = educational.split("- name: SEE capture-ordering benchmark", 1)[1].split("- name: Run engine selftest", 1)[0]
        self.assertEqual(sum(line.lstrip().startswith("if:") for line in see_block.splitlines()), 1)
        self.assertIn("github.event_name == 'workflow_dispatch'", see_block)
        depth = (ROOT / ".github/workflows/search-depth-benchmark.yml").read_text(encoding="utf-8")
        self.assertIn(
            "if: github.event_name == 'workflow_dispatch' && inputs.authorize_performance_benchmarks == 'I_AUTHORIZE_SEARCH_PERFORMANCE_BENCHMARKS'",
            depth,
        )
        self.assertEqual(depth.count("if: github.event_name == 'workflow_dispatch' && inputs.authorize_performance_benchmarks == 'I_AUTHORIZE_SEARCH_PERFORMANCE_BENCHMARKS'"), 3)
        self.assertIn("        default: DENY", depth)


    def test_all_eight_execution_routes_are_hard_disabled_until_reviewed_environment_exists(self):
        for relative, (job, input_name, token) in EXECUTION_GATES.items():
            with self.subTest(workflow=relative):
                text = (ROOT / relative).read_text(encoding="utf-8")
                expected = f"if: ${{{{ false && github.event_name == 'workflow_dispatch' && inputs.{input_name} == '{token}' }}}}"
                self.assertIn(expected, text)
                self.assertRegex(text, rf"(?m)^  {re.escape(job)}:\\n    if: .*false &&")
        validation = (ROOT / ".github/workflows/search-61-resume-validation.yml").read_text(encoding="utf-8")
        self.assertIn("if: ${{ false && github.event_name == 'workflow_dispatch' && inputs.authorize_strict_smoke == 'I_AUTHORIZE_STRICT_SMOKE' }}", validation)
        self.assertIn("  resume-unit:", validation)
        self.assertIn("  artifact-checkpoint:", validation)
        self.assertIn("  artifact-restore:", validation)
    def test_manual_dispatch_defaults_to_deny(self):
        for relative in EXECUTION_GATES:
            with self.subTest(workflow=relative):
                text = (ROOT / relative).read_text(encoding="utf-8")
                self.assertIn("        default: DENY", text)
        validation = (ROOT / ".github/workflows/search-61-resume-validation.yml").read_text(encoding="utf-8")
        self.assertIn("        default: DENY", validation)


if __name__ == "__main__":
    unittest.main()
