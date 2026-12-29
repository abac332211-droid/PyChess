from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
VALIDATION_WORKFLOW = ROOT / ".github" / "workflows" / "educational-arrows-mvp.yml"
VERIFIER = ROOT / "tools" / "verify_required_checks.py"
TRUSTED_WORKFLOW = ROOT / ".github" / "workflows" / "tt-see-authorized-measurements.yml"


class TrustedMeasurementWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.validation = VALIDATION_WORKFLOW.read_text(encoding="utf-8")
        cls.trusted = TRUSTED_WORKFLOW.read_text(encoding="utf-8")
        cls.verifier = VERIFIER.read_text(encoding="utf-8")

    def test_ordinary_validation_workflow_contains_no_benchmark_or_gate_script(self):
        self.assertNotIn("benchmark_tt_history.py", self.validation)
        self.assertNotIn("benchmark_see_ordering.py", self.validation)
        self.assertNotIn("benchmark_execution_authorization.py", self.validation)
        self.assertNotIn("inputs.authorization", self.validation)
        self.assertNotIn("inputs.expected_commit_sha", self.validation)

    def test_ordinary_workflow_keeps_functional_checks(self):
        for expected in (
            "python -m unittest discover -v",
            "python engine.py selftest",
            "python engine.py verify",
            "python engine.py perft",
        ):
            self.assertIn(expected, self.validation)

    def test_measurement_controller_accepts_only_repository_dispatch(self):
        self.assertIn("repository_dispatch:", self.trusted)
        self.assertIn("authorized_tt_see_measurements", self.trusted)
        self.assertNotIn("workflow_dispatch:", self.trusted)

    def test_trusted_controller_checks_out_its_own_policy_source_first(self):
        self.assertIn("ref: ${{ github.workflow_sha }}", self.trusted)
        self.assertIn("path: trusted-policy", self.trusted)
        self.assertIn("python trusted-policy/tools/benchmark_execution_authorization.py", self.trusted)
        self.assertLess(
            self.trusted.index("path: trusted-policy"),
            self.trusted.index("python trusted-policy/tools/benchmark_execution_authorization.py"),
        )

    def test_target_checkout_occurs_only_after_trusted_auth_and_check_verification(self):
        auth = self.trusted.index("python trusted-policy/tools/benchmark_execution_authorization.py")
        verify = self.trusted.index("python trusted-policy/tools/verify_required_checks.py")
        target_checkout = self.trusted.index("path: target")
        tt_run = self.trusted.index("python trusted-policy/tools/benchmark_tt_history.py")
        see_run = self.trusted.index("python trusted-policy/tools/benchmark_see_ordering.py")
        self.assertLess(auth, verify)
        self.assertLess(verify, target_checkout)
        self.assertLess(target_checkout, tt_run)
        self.assertLess(tt_run, see_run)

    def test_target_sha_is_checked_out_and_verified_before_measurements(self):
        self.assertIn("ref: ${{ github.event.client_payload.target_sha }}", self.trusted)
        self.assertIn('actual="$(git -C target rev-parse HEAD)"', self.trusted)
        self.assertIn('if [ "$actual" != "$EXPECTED_TARGET_SHA" ]; then', self.trusted)

    def test_trusted_controller_has_read_only_permissions(self):
        permissions = self.trusted.split("permissions:", 1)[1].split("jobs:", 1)[0]
        self.assertIn("contents: read", permissions)
        self.assertIn("checks: read", permissions)
        self.assertIn("pull-requests: read", permissions)
        self.assertIn("actions: read", permissions)
        self.assertNotIn("contents: write", permissions)

    def test_required_checks_are_bound_to_explicit_workflow_ids_and_paths(self):
        self.assertIn("REQUIRED_WORKFLOW_SOURCES", self.verifier)
        self.assertIn("workflow_id", self.verifier)
        self.assertIn('".github/workflows/educational-arrows-mvp.yml"', self.verifier)
        self.assertIn('".github/workflows/android-apk.yml"', self.verifier)
        self.assertIn("check_suite_id", self.verifier)
        self.assertIn("fetch_workflow_content_fingerprints", self.verifier)
        self.assertIn("protected_sha256", self.verifier)
        self.assertIn("merge_sha256", self.verifier)
        self.assertIn("PR_NUMBER", self.verifier)
        self.assertIn("PR_NUMBER: ${{ github.event.client_payload.pr_number }}", self.trusted)
        self.assertIn("/actions/runs?", self.verifier)

    def test_both_benchmark_steps_are_gated_by_authorization(self):
        lines = self.trusted.splitlines()
        for name in (
            "python trusted-policy/tools/benchmark_tt_history.py",
            "python trusted-policy/tools/benchmark_see_ordering.py",
        ):
            position = next(i for i, line in enumerate(lines) if name in line)
            step_start = max(
                i for i in range(position + 1)
                if lines[i].lstrip().startswith("- name:")
            )
            step_block = "\\n".join(lines[step_start:position + 1])
            self.assertIn("if: steps.authorization.outputs.run == 'true'", step_block)

    def test_measurement_entry_points_require_a_runtime_authorization_guard(self):
        for path in (
            ROOT / "tools" / "benchmark_tt_history.py",
            ROOT / "tools" / "benchmark_see_ordering.py",
        ):
            source = path.read_text(encoding="utf-8")
            self.assertIn("require_authorized_measurement", source)

    def test_trusted_guard_is_imported_before_target_path_is_added(self):
        for path in (
            ROOT / "tools" / "benchmark_tt_history.py",
            ROOT / "tools" / "benchmark_see_ordering.py",
        ):
            source = path.read_text(encoding="utf-8")
            self.assertLess(
                source.index("from benchmark_runtime_guard import require_authorized_measurement"),
                source.index("sys.path.insert(0, str(TARGET_ROOT))"),
            )
            self.assertLess(
                source.index('require_authorized_measurement("tt")') if "benchmark_tt_history" in path.name else source.index('require_authorized_measurement("see")'),
                source.index("from pychess_engine import"),
            )

    def test_controller_executes_trusted_runner_not_target_branch_script(self):
        self.assertIn("python trusted-policy/tools/benchmark_tt_history.py", self.trusted)
        self.assertIn("python trusted-policy/tools/benchmark_see_ordering.py", self.trusted)
        self.assertNotIn("python target/tools/benchmark_tt_history.py", self.trusted)
        self.assertNotIn("python target/tools/benchmark_see_ordering.py", self.trusted)
        self.assertIn("PYCHESS_TT_SEE_AUTHORIZATION_VERIFIED", self.trusted)
        self.assertIn("PYCHESS_TARGET_ROOT", self.trusted)

    def test_immutable_action_references_are_full_commit_shas(self):
        for action in ("actions/checkout@", "actions/setup-python@"):
            lines = [line.strip() for line in self.trusted.splitlines() if action in line]
            self.assertTrue(lines)
            for line in lines:
                revision = line.split("@", 1)[1]
                self.assertRegex(revision, r"^[0-9a-f]{40}$")


if __name__ == "__main__":
    unittest.main()
