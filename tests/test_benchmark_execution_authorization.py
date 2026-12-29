import unittest

from tools.benchmark_execution_authorization import (
    AUTHORIZATION_PHRASE,
    TRUSTED_REPOSITORY,
    TRUSTED_WORKFLOW_PATH,
    decide_execution,
)


OWNER = "abac332211-droid"
MAIN_SHA = "a" * 40
TARGET_SHA = "b" * 40
TRUSTED_WORKFLOW_REF = (
    f"{TRUSTED_REPOSITORY}/{TRUSTED_WORKFLOW_PATH}@refs/heads/main"
)


class BenchmarkExecutionAuthorizationTests(unittest.TestCase):
    def decide(self, **overrides):
        values = {
            "event_name": "repository_dispatch",
            "initial_actor": OWNER,
            "triggering_actor": OWNER,
            "repository_owner": OWNER,
            "repository": TRUSTED_REPOSITORY,
            "run_ref": "refs/heads/main",
            "workflow_ref": TRUSTED_WORKFLOW_REF,
            "workflow_sha": MAIN_SHA,
            "ref_protected": "true",
            "authorization": AUTHORIZATION_PHRASE,
            "expected_target_sha": TARGET_SHA,
        }
        values.update(overrides)
        return decide_execution(**values)

    def test_owner_dispatch_from_protected_main_authorizes_distinct_target_sha(self):
        decision = self.decide()
        self.assertTrue(decision.run)
        self.assertIn(TARGET_SHA, decision.reason)
        self.assertIn(MAIN_SHA, decision.reason)

    def test_target_sha_does_not_need_to_equal_trusted_workflow_sha(self):
        self.assertNotEqual(TARGET_SHA, MAIN_SHA)
        self.assertTrue(self.decide().run)

    def test_pull_request_event_is_denied(self):
        self.assertFalse(self.decide(event_name="pull_request").run)

    def test_push_event_is_denied(self):
        self.assertFalse(self.decide(event_name="push").run)

    def test_workflow_dispatch_is_denied(self):
        self.assertFalse(self.decide(event_name="workflow_dispatch").run)

    def test_unknown_event_is_denied(self):
        self.assertFalse(self.decide(event_name="schedule").run)

    def test_wrong_repository_is_denied(self):
        self.assertFalse(self.decide(repository="attacker/PyChess").run)

    def test_wrong_repository_owner_is_denied(self):
        self.assertFalse(self.decide(repository_owner="another-owner").run)

    def test_non_owner_original_actor_is_denied(self):
        self.assertFalse(self.decide(initial_actor="another-maintainer").run)

    def test_non_owner_triggering_actor_is_denied(self):
        self.assertFalse(self.decide(triggering_actor="another-maintainer").run)

    def test_missing_original_actor_is_denied(self):
        self.assertFalse(self.decide(initial_actor="").run)

    def test_missing_triggering_actor_is_denied(self):
        self.assertFalse(self.decide(triggering_actor="").run)

    def test_non_main_event_ref_is_denied(self):
        self.assertFalse(self.decide(run_ref="refs/heads/ci/attacker").run)

    def test_pull_request_merge_ref_is_denied(self):
        self.assertFalse(self.decide(run_ref="refs/pull/81/merge").run)

    def test_workflow_source_on_target_branch_is_denied(self):
        attacker_ref = TRUSTED_WORKFLOW_REF.replace(
            "@refs/heads/main", "@refs/heads/ci/attacker"
        )
        self.assertFalse(self.decide(workflow_ref=attacker_ref).run)

    def test_wrong_workflow_path_is_denied(self):
        self.assertFalse(
            self.decide(workflow_ref=f"{TRUSTED_REPOSITORY}/.github/workflows/other.yml@refs/heads/main").run
        )

    def test_unprotected_default_branch_is_denied(self):
        self.assertFalse(self.decide(ref_protected="false").run)

    def test_missing_protection_signal_is_denied(self):
        self.assertFalse(self.decide(ref_protected="").run)

    def test_missing_or_malformed_trusted_workflow_sha_is_denied(self):
        self.assertFalse(self.decide(workflow_sha="").run)
        self.assertFalse(self.decide(workflow_sha="1234").run)

    def test_missing_target_sha_is_denied(self):
        self.assertFalse(self.decide(expected_target_sha="").run)

    def test_short_target_sha_is_denied(self):
        self.assertFalse(self.decide(expected_target_sha="abcd1234").run)

    def test_overlong_target_sha_is_denied(self):
        self.assertFalse(self.decide(expected_target_sha="b" * 41).run)

    def test_default_deny_value_is_denied(self):
        self.assertFalse(self.decide(authorization="DENY").run)

    def test_incorrect_authorization_phrase_is_denied(self):
        self.assertFalse(self.decide(authorization="I_AUTHORIZE").run)


if __name__ == "__main__":
    unittest.main()
