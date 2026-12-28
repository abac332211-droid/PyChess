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
            "initial_actor": OWNER,
            "triggering_actor": OWNER,
            "repository_owner": OWNER,
            "authorization": AUTHORIZATION_PHRASE,
            "expected_commit_sha": SHA,
            "workflow_sha": SHA,
        }
        values.update(overrides)
        return decide_execution(**values)

    def test_owner_authorized_dispatch_for_exact_sha_runs(self):
        self.assertTrue(self.decide().run)

    def test_pull_request_never_runs_measurements_automatically(self):
        self.assertFalse(self.decide(event_name="pull_request").run)

    def test_push_never_runs_measurements_automatically(self):
        self.assertFalse(self.decide(event_name="push").run)

    def test_original_non_owner_cannot_authorize(self):
        self.assertFalse(self.decide(initial_actor="another-maintainer").run)

    def test_non_owner_cannot_re_run_owner_authorized_dispatch(self):
        self.assertFalse(self.decide(triggering_actor="another-maintainer").run)

    def test_owner_cannot_re_run_non_owner_dispatch(self):
        self.assertFalse(self.decide(initial_actor="another-maintainer", triggering_actor=OWNER).run)

    def test_missing_initial_actor_fails_closed(self):
        self.assertFalse(self.decide(initial_actor="").run)

    def test_missing_triggering_actor_fails_closed(self):
        self.assertFalse(self.decide(triggering_actor="").run)

    def test_default_deny_value_fails_closed(self):
        self.assertFalse(self.decide(authorization="DENY").run)

    def test_wrong_authorization_phrase_fails_closed(self):
        self.assertFalse(self.decide(authorization="I_AUTHORIZE").run)

    def test_missing_expected_sha_fails_closed(self):
        self.assertFalse(self.decide(expected_commit_sha="").run)

    def test_malformed_expected_sha_fails_closed(self):
        self.assertFalse(self.decide(expected_commit_sha="1234").run)

    def test_expected_sha_mismatch_fails_closed(self):
        self.assertFalse(self.decide(expected_commit_sha="d" * 40).run)

    def test_missing_workflow_sha_fails_closed(self):
        self.assertFalse(self.decide(workflow_sha="").run)

    def test_unknown_event_fails_closed(self):
        self.assertFalse(self.decide(event_name="schedule").run)


if __name__ == "__main__":
    unittest.main()
