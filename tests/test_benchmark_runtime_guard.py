import unittest
from pathlib import Path
from subprocess import CompletedProcess

from tools.benchmark_runtime_guard import (
    BenchmarkExecutionDenied,
    TRUSTED_OWNER,
    TRUSTED_REPOSITORY,
    TRUSTED_WORKFLOW_PATH,
    TRUSTED_WORKFLOW_REF,
    TRUSTED_JOB_ID,
    TRUSTED_JOB_NAME,
    TT_STEP_NAME,
    SEE_STEP_NAME,
    require_authorized_measurement,
)

WORKFLOW_SHA = "c" * 40
EVENT_SHA = "d" * 40
TARGET_SHA = "a" * 40
TARGET_TREE = "b" * 40
RUN_ID = 4242
WORKFLOW_ID = 7654321
RUN_ATTEMPT = 1


def valid_env():
    Path("/tmp/target-checkout").mkdir(parents=True, exist_ok=True)
    return {
        "GITHUB_ACTIONS": "true",
        "GITHUB_REPOSITORY": TRUSTED_REPOSITORY,
        "GITHUB_EVENT_NAME": "repository_dispatch",
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_WORKFLOW_REF": TRUSTED_WORKFLOW_REF,
        "GITHUB_WORKFLOW_SHA": WORKFLOW_SHA,
        "GITHUB_SHA": EVENT_SHA,
        "GITHUB_JOB": TRUSTED_JOB_ID,
        "GITHUB_REF_PROTECTED": "true",
        "GITHUB_RUN_ID": str(RUN_ID),
        "GITHUB_RUN_ATTEMPT": str(RUN_ATTEMPT),
        "GITHUB_TOKEN": "short-lived-actions-token",
        "PYCHESS_TRUSTED_WORKFLOW_SHA": WORKFLOW_SHA,
        "PYCHESS_TT_SEE_AUTHORIZATION_VERIFIED": "true",
        "PYCHESS_TARGET_SHA": TARGET_SHA,
        "PYCHESS_CHECKED_OUT_SHA": TARGET_SHA,
        "PYCHESS_TARGET_TREE_SHA": TARGET_TREE,
        "PYCHESS_TARGET_ROOT": "/tmp/target-checkout",
    }


def valid_job(measurement):
    steps = [
        {"name": "Confirm trusted policy checkout", "status": "completed", "conclusion": "success"},
        {"name": "Evaluate trusted owner authorization before target checkout", "status": "completed", "conclusion": "success"},
        {"name": "Verify all four required CI checks on the exact target SHA", "status": "completed", "conclusion": "success"},
        {"name": "Checkout the exact authorized target commit", "status": "completed", "conclusion": "success"},
        {"name": "Verify target checkout and record benchmark-source hashes", "status": "completed", "conclusion": "success"},
    ]
    if measurement == "see":
        steps.append({"name": TT_STEP_NAME, "status": "completed", "conclusion": "success"})
    steps.append({
        "name": TT_STEP_NAME if measurement == "tt" else SEE_STEP_NAME,
        "status": "in_progress",
        "conclusion": None,
    })
    return {"id": 123, "name": TRUSTED_JOB_NAME, "status": "in_progress", "conclusion": None, "steps": steps}


def valid_api(measurement):
    run = {
        "id": RUN_ID, "run_attempt": RUN_ATTEMPT, "event": "repository_dispatch",
        "head_branch": "main", "head_sha": EVENT_SHA, "status": "in_progress",
        "conclusion": None, "workflow_id": WORKFLOW_ID,
        "repository": {"id": 1488040509, "full_name": TRUSTED_REPOSITORY},
        "actor": {"login": TRUSTED_OWNER}, "triggering_actor": {"login": TRUSTED_OWNER},
    }
    workflow = {"path": TRUSTED_WORKFLOW_PATH, "state": "active"}
    jobs = {"total_count": 1, "jobs": [valid_job(measurement)]}

    def get(url, token):
        if url.endswith(f"/actions/runs/{RUN_ID}"):
            return run
        if url.endswith(f"/actions/workflows/{WORKFLOW_ID}"):
            return workflow
        if url.endswith(f"/attempts/{RUN_ATTEMPT}/jobs?per_page=100&page=1"):
            return jobs
        raise AssertionError(f"Unexpected API URL: {url}")
    return get


class BenchmarkRuntimeGuardTests(unittest.TestCase):
    def setUp(self):
        self.policy_root = Path("/tmp/trusted-policy")
        def git_runner(args, *, cwd, **kwargs):
            revision = args[-1]
            value = WORKFLOW_SHA if Path(cwd).resolve() == self.policy_root.resolve() else (
                TARGET_TREE if revision == "HEAD^{tree}" else TARGET_SHA
            )
            return CompletedProcess(args, 0, stdout=value + "\n", stderr="")
        self.git_runner = git_runner

    def test_direct_local_execution_is_denied_before_github_api_access(self):
        called = []
        with self.assertRaises(BenchmarkExecutionDenied):
            require_authorized_measurement(
                "tt", environ={}, api_get=lambda *args: called.append(args),
                git_runner=self.git_runner, policy_root=self.policy_root,
            )
        self.assertEqual(called, [])

    def test_push_pull_request_workflow_dispatch_and_workflow_call_are_denied(self):
        for event in ("push", "pull_request", "workflow_dispatch", "workflow_call"):
            env = valid_env()
            env["GITHUB_EVENT_NAME"] = event
            with self.subTest(event=event), self.assertRaises(BenchmarkExecutionDenied):
                require_authorized_measurement(
                    "tt", environ=env, api_get=valid_api("tt"),
                    git_runner=self.git_runner, policy_root=self.policy_root,
                )

    def test_untrusted_branch_repository_job_or_workflow_is_denied(self):
        for key, value in (
            ("GITHUB_REF", "refs/heads/feature"),
            ("GITHUB_REPOSITORY", "attacker/PyChess"),
            ("GITHUB_WORKFLOW_REF", f"{TRUSTED_REPOSITORY}/{TRUSTED_WORKFLOW_PATH}@refs/heads/feature"),
            ("GITHUB_JOB", "other-job"),
        ):
            env = valid_env()
            env[key] = value
            with self.subTest(key=key), self.assertRaises(BenchmarkExecutionDenied):
                require_authorized_measurement(
                    "tt", environ=env, api_get=valid_api("tt"),
                    git_runner=self.git_runner, policy_root=self.policy_root,
                )

    def test_missing_authorization_workflow_sha_or_token_is_denied(self):
        for key in (
            "PYCHESS_TT_SEE_AUTHORIZATION_VERIFIED",
            "PYCHESS_TRUSTED_WORKFLOW_SHA",
            "GITHUB_WORKFLOW_SHA",
            "GITHUB_TOKEN",
        ):
            env = valid_env()
            env.pop(key)
            with self.subTest(key=key), self.assertRaises(BenchmarkExecutionDenied):
                require_authorized_measurement(
                    "tt", environ=env, api_get=valid_api("tt"),
                    git_runner=self.git_runner, policy_root=self.policy_root,
                )

    def test_target_sha_or_tree_mismatch_is_denied(self):
        for key in ("PYCHESS_CHECKED_OUT_SHA", "PYCHESS_TARGET_TREE_SHA"):
            env = valid_env()
            env[key] = "f" * 40
            with self.subTest(key=key), self.assertRaises(BenchmarkExecutionDenied):
                require_authorized_measurement(
                    "tt", environ=env, api_get=valid_api("tt"),
                    git_runner=self.git_runner, policy_root=self.policy_root,
                )

    def test_workflow_rerun_attempt_two_is_denied(self):
        env = valid_env()
        env["GITHUB_RUN_ATTEMPT"] = "2"
        with self.assertRaises(BenchmarkExecutionDenied):
            require_authorized_measurement(
                "tt", environ=env, api_get=valid_api("tt"),
                git_runner=self.git_runner, policy_root=self.policy_root,
            )

    def test_github_api_failure_fails_closed(self):
        with self.assertRaises(BenchmarkExecutionDenied):
            require_authorized_measurement(
                "tt", environ=valid_env(),
                api_get=lambda *args: (_ for _ in ()).throw(BenchmarkExecutionDenied("API unavailable")),
                git_runner=self.git_runner, policy_root=self.policy_root,
            )

    def test_authorized_tt_step_requires_exact_live_run_and_successful_prechecks(self):
        require_authorized_measurement(
            "tt", environ=valid_env(), api_get=valid_api("tt"),
            git_runner=self.git_runner, policy_root=self.policy_root,
        )

    def test_see_step_requires_successful_tt_step_first(self):
        require_authorized_measurement(
            "see", environ=valid_env(), api_get=valid_api("see"),
            git_runner=self.git_runner, policy_root=self.policy_root,
        )
        def missing_tt_step(url, token):
            response = valid_api("see")(url, token)
            if url.endswith(f"/attempts/{RUN_ATTEMPT}/jobs?per_page=100&page=1"):
                response["jobs"][0]["steps"] = [
                    item for item in response["jobs"][0]["steps"] if item["name"] != TT_STEP_NAME
                ]
            return response
        with self.assertRaises(BenchmarkExecutionDenied):
            require_authorized_measurement(
                "see", environ=valid_env(), api_get=missing_tt_step,
                git_runner=self.git_runner, policy_root=self.policy_root,
            )


if __name__ == "__main__":
    unittest.main()
