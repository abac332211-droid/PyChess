import unittest
from unittest.mock import patch

from tools.verify_required_checks import (
    CheckValidationError,
    REQUIRED_CHECKS,
    REQUIRED_INTEGRATION_ID,
    REQUIRED_RULESET_ID,
    REQUIRED_WORKFLOW_SOURCES,
    TRUSTED_REPOSITORY,
    TRUSTED_REPOSITORY_ID,
    evaluate_required_checks,
    fetch_workflow_runs,
    fetch_associated_pull_requests,
    fetch_pull_request_reviews,
    validate_independent_approval,
    validate_required_ruleset,
)


SHA = "b" * 40
OWNER = "repo-owner"


def _suite_ids():
    sources = list(dict.fromkeys(REQUIRED_WORKFLOW_SOURCES.values()))
    return {source: 9000 + index for index, source in enumerate(sources)}


def successful_workflow_runs(sha=SHA):
    runs = []
    for index, ((workflow_id, path), suite_id) in enumerate(_suite_ids().items()):
        runs.append(
            {
                "id": 2000 + index,
                "name": "approved workflow",
                "workflow_id": workflow_id,
                "path": path,
                "head_sha": sha,
                "event": "pull_request",
                "status": "completed",
                "conclusion": "success",
                "check_suite_id": suite_id,
                "repository": {"id": TRUSTED_REPOSITORY_ID},
                "pull_requests": [
                    {
                        "head": {"sha": sha, "repo": {"id": TRUSTED_REPOSITORY_ID}},
                        "base": {"ref": "main", "repo": {"id": TRUSTED_REPOSITORY_ID}},
                    }
                ],
            }
        )
    return runs


def successful_runs(sha=SHA):
    suite_ids = _suite_ids()
    return [
        {
            "id": 1000 + index,
            "name": name,
            "head_sha": sha,
            "status": "completed",
            "conclusion": "success",
            "started_at": f"2026-12-29T05:{index:02d}:00Z",
            "app": {"id": REQUIRED_INTEGRATION_ID},
            "check_suite": {"id": suite_ids[REQUIRED_WORKFLOW_SOURCES[name]]},
        }
        for index, name in enumerate(REQUIRED_CHECKS, start=1)
    ]


def valid_ruleset():
    return {
        "id": REQUIRED_RULESET_ID,
        "target": "branch",
        "enforcement": "active",
        "conditions": {
            "ref_name": {
                "include": ["refs/heads/main"],
                "exclude": [],
            }
        },
        "bypass_actors": [],
        "rules": [
            {
                "type": "required_status_checks",
                "parameters": {
                    "strict_required_status_checks_policy": True,
                    "required_status_checks": [
                        {"context": name, "integration_id": REQUIRED_INTEGRATION_ID}
                        for name in REQUIRED_CHECKS
                    ],
                },
            }
        ],
    }


def valid_pr():
    return {
        "number": 81,
        "state": "open",
        "merged": False,
        "merged_at": None,
        "head": {"sha": SHA},
        "base": {"ref": "main"},
        "user": {"login": OWNER},
    }


def valid_approval():
    return {
        "id": 1,
        "user": {"login": "independent-reviewer", "type": "User"},
        "state": "APPROVED",
        "commit_id": SHA,
        "submitted_at": "2026-12-29T06:00:00Z",
    }


class RequiredCheckVerificationTests(unittest.TestCase):
    def test_all_four_required_checks_pass_on_exact_target_sha(self):
        results = evaluate_required_checks(successful_runs(), successful_workflow_runs(), SHA)
        self.assertEqual(len(results), 4)
        self.assertTrue(
            all(row.status == "completed" and row.conclusion == "success" for row in results)
        )

    def test_missing_required_check_fails_closed(self):
        runs = successful_runs()
        runs.pop()
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(runs, successful_workflow_runs(), SHA)

    def test_skipped_required_check_is_not_a_pass(self):
        runs = successful_runs()
        runs[0]["conclusion"] = "skipped"
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(runs, successful_workflow_runs(), SHA)

    def test_in_progress_required_check_is_not_a_pass(self):
        runs = successful_runs()
        runs[1]["status"] = "in_progress"
        runs[1]["conclusion"] = None
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(runs, successful_workflow_runs(), SHA)

    def test_failure_required_check_is_not_a_pass(self):
        runs = successful_runs()
        runs[2]["conclusion"] = "failure"
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(runs, successful_workflow_runs(), SHA)

    def test_check_for_another_sha_is_not_accepted(self):
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(successful_runs(sha="c" * 40), successful_workflow_runs(), SHA)

    def test_check_from_another_github_app_is_not_accepted(self):
        runs = successful_runs()
        runs[0]["app"]["id"] = 42
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(runs, successful_workflow_runs(), SHA)


    def test_same_name_sha_and_app_from_an_unapproved_workflow_is_rejected(self):
        workflow_runs = successful_workflow_runs()
        workflow_runs[0]["workflow_id"] = 999999
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(successful_runs(), workflow_runs, SHA)

    def test_same_name_sha_and_app_from_an_unapproved_workflow_path_is_rejected(self):
        workflow_runs = successful_workflow_runs()
        workflow_runs[0]["path"] = ".github/workflows/untrusted.yml"
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(successful_runs(), workflow_runs, SHA)

    def test_check_run_without_matching_check_suite_workflow_is_rejected(self):
        runs = successful_runs()
        runs[0]["check_suite"]["id"] = 999999
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(runs, successful_workflow_runs(), SHA)

    def test_duplicate_workflow_run_for_check_suite_is_ambiguous_and_rejected(self):
        workflow_runs = successful_workflow_runs()
        workflow_runs.append(dict(workflow_runs[0]))
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(successful_runs(), workflow_runs, SHA)

    def test_workflow_run_for_another_sha_is_rejected(self):
        workflow_runs = successful_workflow_runs()
        workflow_runs[0]["head_sha"] = "c" * 40
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(successful_runs(), workflow_runs, SHA)

    def test_workflow_run_from_another_repository_is_rejected(self):
        workflow_runs = successful_workflow_runs()
        workflow_runs[0]["repository"]["id"] = 42
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(successful_runs(), workflow_runs, SHA)

    def test_workflow_run_not_from_pull_request_event_is_rejected(self):
        workflow_runs = successful_workflow_runs()
        workflow_runs[0]["event"] = "workflow_dispatch"
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(successful_runs(), workflow_runs, SHA)

    def test_failed_workflow_run_is_not_accepted_even_if_check_run_says_success(self):
        workflow_runs = successful_workflow_runs()
        workflow_runs[0]["conclusion"] = "failure"
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(successful_runs(), workflow_runs, SHA)

    def test_newer_failed_workflow_cannot_be_hidden_by_an_older_success(self):
        import copy

        workflow_runs = successful_workflow_runs()
        failed_run = copy.deepcopy(workflow_runs[0])
        failed_run["id"] += 1
        failed_run["check_suite_id"] = 19999
        failed_run["conclusion"] = "failure"
        workflow_runs.append(failed_run)

        runs = successful_runs()
        newer_check = dict(runs[0])
        newer_check["id"] += 100
        newer_check["check_suite"] = {"id": 19999}
        newer_check["started_at"] = "2026-12-29T07:00:00Z"
        runs.append(newer_check)

        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(runs, workflow_runs, SHA)

    def test_latest_in_progress_attempt_overrides_older_success(self):
        runs = successful_runs()
        newer = dict(runs[0])
        newer.update({
            "id": 2001,
            "status": "in_progress",
            "conclusion": None,
            "started_at": "2026-12-29T06:00:00Z",
        })
        runs.append(newer)
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(runs, successful_workflow_runs(), SHA)

    def test_latest_failure_overrides_older_success(self):
        runs = successful_runs()
        newer = dict(runs[0])
        newer.update({
            "id": 2002,
            "status": "completed",
            "conclusion": "failure",
            "started_at": "2026-12-29T06:00:00Z",
        })
        runs.append(newer)
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(runs, successful_workflow_runs(), SHA)

    def test_newer_success_overrides_older_failure(self):
        runs = successful_runs()
        older_failure = dict(runs[0])
        older_failure.update({
            "id": 2003,
            "status": "completed",
            "conclusion": "failure",
            "started_at": "2026-12-29T04:00:00Z",
        })
        runs.append(older_failure)
        results = evaluate_required_checks(runs, successful_workflow_runs(), SHA)
        self.assertEqual(results[0].check_run_id, runs[0]["id"])

    def test_malformed_target_sha_fails_closed(self):
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(successful_runs(), successful_workflow_runs(), "1234")

    def test_no_check_runs_fails_closed(self):
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks([], successful_workflow_runs(), SHA)

    def test_live_ruleset_shape_is_accepted(self):
        validate_required_ruleset(valid_ruleset())

    def test_inactive_ruleset_is_rejected(self):
        ruleset = valid_ruleset()
        ruleset["enforcement"] = "disabled"
        with self.assertRaises(CheckValidationError):
            validate_required_ruleset(ruleset)

    def test_ruleset_not_scoped_to_main_is_rejected(self):
        ruleset = valid_ruleset()
        ruleset["conditions"]["ref_name"]["include"] = ["refs/heads/release"]
        with self.assertRaises(CheckValidationError):
            validate_required_ruleset(ruleset)

    def test_ruleset_with_bypass_actor_is_rejected(self):
        ruleset = valid_ruleset()
        ruleset["bypass_actors"] = [{"actor_id": 1, "actor_type": "User", "bypass_mode": "always"}]
        with self.assertRaises(CheckValidationError):
            validate_required_ruleset(ruleset)

    def test_unknown_bypass_actor_state_is_rejected(self):
        ruleset = valid_ruleset()
        ruleset["bypass_actors"] = None
        with self.assertRaises(CheckValidationError):
            validate_required_ruleset(ruleset)

    def test_ruleset_without_strict_checks_is_rejected(self):
        ruleset = valid_ruleset()
        ruleset["rules"][0]["parameters"]["strict_required_status_checks_policy"] = False
        with self.assertRaises(CheckValidationError):
            validate_required_ruleset(ruleset)

    def test_ruleset_with_missing_or_extra_context_is_rejected(self):
        ruleset = valid_ruleset()
        ruleset["rules"][0]["parameters"]["required_status_checks"].pop()
        with self.assertRaises(CheckValidationError):
            validate_required_ruleset(ruleset)

    def test_ruleset_with_wrong_integration_id_is_rejected(self):
        ruleset = valid_ruleset()
        ruleset["rules"][0]["parameters"]["required_status_checks"][0]["integration_id"] = 42
        with self.assertRaises(CheckValidationError):
            validate_required_ruleset(ruleset)

    def test_exact_sha_independent_human_approval_is_accepted(self):
        pr_number, reviewer = validate_independent_approval(
            [valid_pr()], {81: [valid_approval()]}, SHA, OWNER
        )
        self.assertEqual(pr_number, 81)
        self.assertEqual(reviewer, "independent-reviewer")

    @patch("tools.verify_required_checks._request_json")
    def test_associated_pull_requests_are_fully_paginated(self, request_json):
        first_page = [{"number": index} for index in range(100)]
        second_page = [{"number": 100}]
        request_json.side_effect = [first_page, second_page]
        results = fetch_associated_pull_requests(SHA, "token")
        self.assertEqual(len(results), 101)
        self.assertIn("page=1", request_json.call_args_list[0].args[0])
        self.assertIn("page=2", request_json.call_args_list[1].args[0])

    @patch("tools.verify_required_checks._request_json")
    def test_workflow_runs_are_fully_paginated(self, request_json):
        first_page = {"total_count": 101, "workflow_runs": [{"id": index} for index in range(100)]}
        second_page = {"total_count": 101, "workflow_runs": [{"id": 100}]}
        request_json.side_effect = [first_page, second_page]
        results = fetch_workflow_runs(TRUSTED_REPOSITORY, SHA)
        self.assertEqual(len(results), 101)
        self.assertIn("page=1", request_json.call_args_list[0].args[0])
        self.assertIn("page=2", request_json.call_args_list[1].args[0])
        self.assertEqual(request_json.call_args_list[0].args[1:], ())

    @patch("tools.verify_required_checks._request_json")
    def test_incomplete_workflow_run_pagination_fails_closed(self, request_json):
        first_page = {"total_count": 101, "workflow_runs": [{"id": index} for index in range(100)]}
        second_page = {"total_count": 101, "workflow_runs": []}
        request_json.side_effect = [first_page, second_page]
        with self.assertRaises(CheckValidationError):
            fetch_workflow_runs(TRUSTED_REPOSITORY, SHA)

    @patch("tools.verify_required_checks._request_json")
    def test_reviews_are_fully_paginated(self, request_json):
        first_page = [{"id": index} for index in range(100)]
        second_page = [{"id": 100}]
        request_json.side_effect = [first_page, second_page]
        results = fetch_pull_request_reviews(81, "token")
        self.assertEqual(len(results), 101)
        self.assertIn("page=1", request_json.call_args_list[0].args[0])
        self.assertIn("page=2", request_json.call_args_list[1].args[0])

    def test_no_associated_pr_is_rejected(self):
        with self.assertRaises(CheckValidationError):
            validate_independent_approval([], {}, SHA, OWNER)

    def test_pr_for_different_head_sha_is_rejected(self):
        pr = valid_pr()
        pr["head"]["sha"] = "c" * 40
        with self.assertRaises(CheckValidationError):
            validate_independent_approval([pr], {81: [valid_approval()]}, SHA, OWNER)

    def test_pr_not_targeting_main_is_rejected(self):
        pr = valid_pr()
        pr["base"]["ref"] = "release"
        with self.assertRaises(CheckValidationError):
            validate_independent_approval([pr], {81: [valid_approval()]}, SHA, OWNER)

    def test_pr_author_cannot_approve_their_own_change(self):
        review = valid_approval()
        review["user"]["login"] = OWNER
        with self.assertRaises(CheckValidationError):
            validate_independent_approval([valid_pr()], {81: [review]}, SHA, OWNER)

    def test_repository_owner_cannot_be_the_independent_reviewer(self):
        review = valid_approval()
        review["user"]["login"] = OWNER
        with self.assertRaises(CheckValidationError):
            validate_independent_approval([valid_pr()], {81: [review]}, SHA, OWNER)

    def test_bot_approval_is_rejected(self):
        review = valid_approval()
        review["user"].update({"login": "review-bot", "type": "Bot"})
        with self.assertRaises(CheckValidationError):
            validate_independent_approval([valid_pr()], {81: [review]}, SHA, OWNER)

    def test_approval_for_an_older_sha_is_rejected(self):
        review = valid_approval()
        review["commit_id"] = "c" * 40
        with self.assertRaises(CheckValidationError):
            validate_independent_approval([valid_pr()], {81: [review]}, SHA, OWNER)

    def test_later_change_request_supersedes_same_reviewers_approval(self):
        approval = valid_approval()
        change_request = dict(approval)
        change_request.update({
            "id": 2,
            "state": "CHANGES_REQUESTED",
            "submitted_at": "2026-12-29T06:05:00Z",
        })
        with self.assertRaises(CheckValidationError):
            validate_independent_approval(
                [valid_pr()], {81: [approval, change_request]}, SHA, OWNER
            )

    def test_current_independent_change_request_blocks_other_approval(self):
        approval = valid_approval()
        change_request = {
            "id": 2,
            "user": {"login": "second-reviewer", "type": "User"},
            "state": "CHANGES_REQUESTED",
            "commit_id": SHA,
            "submitted_at": "2026-12-29T06:05:00Z",
        }
        with self.assertRaises(CheckValidationError):
            validate_independent_approval(
                [valid_pr()], {81: [approval, change_request]}, SHA, OWNER
            )
    def test_pr_author_change_request_blocks_independent_approval(self):
        approval = valid_approval()
        author_request = {
            "id": 3,
            "user": {"login": OWNER, "type": "User"},
            "state": "CHANGES_REQUESTED",
            "commit_id": SHA,
            "submitted_at": "2026-12-29T06:05:00Z",
        }
        with self.assertRaises(CheckValidationError):
            validate_independent_approval(
                [valid_pr()], {81: [approval, author_request]}, SHA, OWNER
            )

    def test_closed_unmerged_pr_is_not_a_measurement_target(self):
        pr = valid_pr()
        pr["state"] = "closed"
        pr["merged"] = False
        with self.assertRaises(CheckValidationError):
            validate_independent_approval([pr], {81: [valid_approval()]}, SHA, OWNER)

    def test_change_request_on_any_associated_pr_blocks_same_sha_approval(self):
        second_pr = valid_pr()
        second_pr["number"] = 82
        second_pr["user"] = {"login": "second-author"}
        second_request = {
            "id": 4,
            "user": {"login": "second-reviewer", "type": "User"},
            "state": "CHANGES_REQUESTED",
            "commit_id": SHA,
            "submitted_at": "2026-12-29T06:15:00Z",
        }
        with self.assertRaises(CheckValidationError):
            validate_independent_approval(
                [valid_pr(), second_pr],
                {81: [valid_approval()], 82: [second_request]},
                SHA,
                OWNER,
            )

    def test_merged_pr_can_be_measurement_target_with_exact_independent_approval(self):
        pr = valid_pr()
        pr["state"] = "closed"
        pr["merged"] = True
        pr["merged_at"] = "2026-12-29T06:10:00Z"
        number, reviewer = validate_independent_approval(
            [pr], {81: [valid_approval()]}, SHA, OWNER
        )
        self.assertEqual(number, 81)
        self.assertEqual(reviewer, "independent-reviewer")


if __name__ == "__main__":
    unittest.main()
