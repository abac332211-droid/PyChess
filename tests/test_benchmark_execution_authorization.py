import unittest

from tools.benchmark_execution_authorization import (
    AUTHORIZATION_PHRASE,
    decide_execution,
)


OWNER = "abac332211-droid"
SHA = "c" * 40


class BenchmarkExecutionAuthorizationTests(unittest.TestCase):
    def decide(self, **overrides):
        values = {
            "event_name": "workflow_dispatch",
            "actor": OWNER,
            "repository_owner": OWNER,
            "authorization": AUTHORIZATION_PHRASE,
            "expected_commit_sha": SHA,
            "workflow_sha": SHA,
        }
        values.update(overrides)
        return decide_execution(**values)

    def test_owner_authorized_dispatch_for_exact_sha_runs(self):
        decision = self.decide()
        self.assertTrue(decision.run)

    def test_pull_request_never_runs_measurements_automatically(self):
        decision = self.decide(event_name="pull_request")
        self.assertFalse(decision.run)

    def test_push_never_runs_measurements_automatically(self):
        decision = self.decide(event_name="push")
        self.assertFalse(decision.run)

    def test_non_owner_cannot_authorize(self):
        decision = self.decide(actor="another-maintainer")
        self.assertFalse(decision.run)

    def test_missing_actor_fails_closed(self):
        decision = self.decide(actor="")
        self.assertFalse(decision.run)

    def test_default_deny_value_fails_closed(self):
        decision = self.decide(authorization="DENY")
        self.assertFalse(decision.run)

    def test_wrong_authorization_phrase_fails_closed(self):
        decision = self.decide(authorization="I_AUTHORIZE")
        self.assertFalse(decision.run)

    def test_missing_expected_sha_fails_closed(self):
        decision = self.decide(expected_commit_sha="")
        self.assertFalse(decision.run)

    def test_malformed_expected_sha_fails_closed(self):
        decision = self.decide(expected_commit_sha="1234")
        self.assertFalse(decision.run)

    def test_expected_sha_mismatch_fails_closed(self):
        decision = self.decide(expected_commit_sha="d" * 40)
        self.assertFalse(decision.run)

    def test_missing_workflow_sha_fails_closed(self):
        decision = self.decide(workflow_sha="")
        self.assertFalse(decision.run)

    def test_unknown_event_fails_closed(self):
        decision = self.decide(event_name="schedule")
        self.assertFalse(decision.run)


if __name__ == "__main__":
    unittest.main()
