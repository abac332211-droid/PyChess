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
    evaluate_required_checks as _evaluate_required_checks,
    fetch_workflow_runs,
    fetch_associated_pull_requests,
    fetch_pull_request_reviews,
    validate_independent_approval as _validate_independent_approval,
    fetch_workflow_content_fingerprints,
    validate_required_ruleset,
)


SHA = "b" * 40
BASE_SHA = "d" * 40
MERGE_SHA = "e" * 40
OWNER = "repo-owner"
PR_NUMBER = 81
OWNER_ID = 1
REVIEWER_ID = 2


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
                "run_attempt": 1,
                "workflow_sha": MERGE_SHA,
                "referenced_workflows": [],
                "repository": {"id": TRUSTED_REPOSITORY_ID, "full_name": TRUSTED_REPOSITORY},
                "pull_requests": [
                    {
                        "number": PR_NUMBER,
                        "head": {"sha": sha, "repo": {"id": TRUSTED_REPOSITORY_ID, "full_name": TRUSTED_REPOSITORY}},
                        "base": {"ref": "main", "sha": BASE_SHA, "repo": {"id": TRUSTED_REPOSITORY_ID, "full_name": TRUSTED_REPOSITORY}},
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
            "check_suite": {"id": suite_ids[REQUIRED_WORKFLOW_SOURCES[name]], "head_sha": sha},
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
            {"type": "pull_request", "parameters": {"required_approving_review_count": 1}},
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
        "head": {"sha": SHA, "repo": {"id": TRUSTED_REPOSITORY_ID, "full_name": TRUSTED_REPOSITORY}},
        "base": {"ref": "main", "sha": BASE_SHA, "repo": {"id": TRUSTED_REPOSITORY_ID, "full_name": TRUSTED_REPOSITORY}},
        "user": {"login": OWNER, "id": OWNER_ID},
    }


def valid_approval():
    return {
        "id": 1,
        "user": {"login": "independent-reviewer", "id": REVIEWER_ID, "type": "User"},
        "state": "APPROVED",
        "commit_id": SHA,
        "submitted_at": "2026-12-29T06:00:00Z",
    }


def successful_workflow_fingerprints():
    evidence = {}
    for _workflow_id, path in set(REQUIRED_WORKFLOW_SOURCES.values()):
        evidence[path] = {
            "protected_base_sha": BASE_SHA,
            "target_head_sha": SHA,
            "merge_commit_sha": MERGE_SHA,
            "protected_sha256": "a" * 64,
            "merge_sha256": "a" * 64,
        }
    return evidence


def evaluate_required_checks(check_runs, workflow_runs, target_sha, fingerprints=None, pr_number=PR_NUMBER):
    return _evaluate_required_checks(
        check_runs,
        workflow_runs,
        target_sha,
        pr_number,
        BASE_SHA,
        successful_workflow_fingerprints() if fingerprints is None else fingerprints,
    )


def validate_independent_approval(pull_requests, reviews_by_pr, target_sha, repository_owner):
    return _validate_independent_approval(
        pull_requests, reviews_by_pr, target_sha, repository_owner, PR_NUMBER, BASE_SHA
    )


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

    def test_ruleset_zero_approval_count_is_accepted_when_exact_sha_review_is_checked_separately(self):
        ruleset = valid_ruleset()
        next(rule for rule in ruleset["rules"] if rule["type"] == "pull_request")["parameters"]["required_approving_review_count"] = 0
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
        next(rule for rule in ruleset["rules"] if rule["type"] == "required_status_checks")["parameters"]["strict_required_status_checks_policy"] = False
        with self.assertRaises(CheckValidationError):
            validate_required_ruleset(ruleset)

    def test_ruleset_with_missing_or_extra_context_is_rejected(self):
        ruleset = valid_ruleset()
        next(rule for rule in ruleset["rules"] if rule["type"] == "required_status_checks")["parameters"]["required_status_checks"].pop()
        with self.assertRaises(CheckValidationError):
            validate_required_ruleset(ruleset)

    def test_ruleset_with_wrong_integration_id_is_rejected(self):
        ruleset = valid_ruleset()
        next(rule for rule in ruleset["rules"] if rule["type"] == "required_status_checks")["parameters"]["required_status_checks"][0]["integration_id"] = 42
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
            "user": {"login": "second-reviewer", "id": 3, "type": "User"},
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
            "user": {"login": OWNER, "id": OWNER_ID, "type": "User"},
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
        second_pr["user"] = {"login": "second-author", "id": 4}
        second_request = {
            "id": 4,
            "user": {"login": "second-reviewer", "id": 3, "type": "User"},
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

    def test_same_workflow_id_and_path_with_changed_merge_bytes_is_rejected(self):
        fingerprints = successful_workflow_fingerprints()
        path = REQUIRED_WORKFLOW_SOURCES[REQUIRED_CHECKS[0]][1]
        fingerprints[path]["merge_sha256"] = "f" * 64
        with self.assertRaises(CheckValidationError):
            _evaluate_required_checks(
                successful_runs(), successful_workflow_runs(), SHA,
                PR_NUMBER, BASE_SHA, fingerprints,
            )

    def test_missing_trusted_workflow_fingerprint_is_rejected(self):
        with self.assertRaises(CheckValidationError):
            _evaluate_required_checks(
                successful_runs(), successful_workflow_runs(), SHA,
                PR_NUMBER, BASE_SHA, {},
            )

    def test_missing_or_invalid_pr_number_is_rejected(self):
        from tools.verify_required_checks import parse_pr_number
        for value in (None, "", "0", "81x", True):
            with self.subTest(value=value):
                with self.assertRaises(CheckValidationError):
                    parse_pr_number(value)

    def test_required_check_from_another_pr_with_same_sha_is_rejected(self):
        workflow_runs = successful_workflow_runs()
        workflow_runs[0]["pull_requests"][0]["number"] = 82
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(successful_runs(), workflow_runs, SHA)

    def test_latest_workflow_rerun_in_progress_blocks_old_success(self):
        workflow_runs = successful_workflow_runs()
        workflow_runs[0]["status"] = "in_progress"
        workflow_runs[0]["conclusion"] = None
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(successful_runs(), workflow_runs, SHA)

    def test_workflow_run_without_platform_workflow_sha_is_rejected(self):
        workflow_runs = successful_workflow_runs()
        workflow_runs[0].pop("workflow_sha")
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(successful_runs(), workflow_runs, SHA)

    def test_workflow_run_with_unrelated_workflow_sha_is_rejected(self):
        workflow_runs = successful_workflow_runs()
        workflow_runs[0]["workflow_sha"] = "f" * 40
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(successful_runs(), workflow_runs, SHA)

    def test_check_suite_head_sha_must_match_target(self):
        checks = successful_runs()
        checks[0]["check_suite"]["head_sha"] = "c" * 40
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(checks, successful_workflow_runs(), SHA)

    def test_missing_workflow_run_attempt_is_rejected(self):
        workflow_runs = successful_workflow_runs()
        del workflow_runs[0]["run_attempt"]
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(successful_runs(), workflow_runs, SHA)

    def test_ruleset_without_required_approval_is_rejected(self):
        ruleset = valid_ruleset()
        next(rule for rule in ruleset["rules"] if rule["type"] == "pull_request")["parameters"]["required_approving_review_count"] = 0
        with self.assertRaises(CheckValidationError):
            validate_required_ruleset(ruleset)

    def test_pr_82_approval_cannot_satisfy_pr_81_even_with_same_sha(self):
        other_pr = valid_pr()
        other_pr["number"] = 82
        with self.assertRaises(CheckValidationError):
            _validate_independent_approval(
                [other_pr], {82: [valid_approval()]}, SHA, OWNER, PR_NUMBER, BASE_SHA
            )

    def test_pr_81_with_old_head_approval_is_rejected(self):
        approval = valid_approval()
        approval["commit_id"] = "c" * 40
        with self.assertRaises(CheckValidationError):
            _validate_independent_approval(
                [valid_pr()], {81: [approval]}, SHA, OWNER, PR_NUMBER, BASE_SHA
            )

    def test_duplicate_pr_metadata_is_rejected(self):
        with self.assertRaises(CheckValidationError):
            _validate_independent_approval(
                [valid_pr(), valid_pr()], {81: [valid_approval()]},
                SHA, OWNER, PR_NUMBER, BASE_SHA,
            )

    def test_pr_repository_mismatch_is_rejected(self):
        pr = valid_pr()
        pr["head"]["repo"]["id"] = 42
        with self.assertRaises(CheckValidationError):
            _validate_independent_approval(
                [pr], {81: [valid_approval()]}, SHA, OWNER, PR_NUMBER, BASE_SHA
            )

    def test_copilot_official_bot_identity_approval_is_recognized(self):
        review = valid_approval()
        review["user"] = {
            "login": "copilot-pull-request-reviewer[bot]",
            "id": 175728472,
            "type": "Bot",
        }
        number, reviewer = _validate_independent_approval(
            [valid_pr()], {81: [review]}, SHA, OWNER, PR_NUMBER, BASE_SHA
        )
        self.assertEqual(number, 81)
        self.assertEqual(reviewer, "copilot-pull-request-reviewer[bot]")

    def test_copilot_comment_is_not_an_approval(self):
        review = valid_approval()
        review["user"] = {
            "login": "copilot-pull-request-reviewer[bot]",
            "id": 175728472,
            "type": "Bot",
        }
        review["state"] = "COMMENTED"
        with self.assertRaises(CheckValidationError):
            _validate_independent_approval(
                [valid_pr()], {81: [review]}, SHA, OWNER, PR_NUMBER, BASE_SHA
            )

    def test_similar_named_unapproved_bot_is_rejected(self):
        review = valid_approval()
        review["user"] = {
            "login": "copilot-code-review[bot]",
            "id": 175728473,
            "type": "Bot",
        }
        with self.assertRaises(CheckValidationError):
            _validate_independent_approval(
                [valid_pr()], {81: [review]}, SHA, OWNER, PR_NUMBER, BASE_SHA
            )

    def test_copilot_login_without_bot_type_is_not_trusted_as_copilot(self):
        review = valid_approval()
        review["user"] = {
            "login": "copilot-pull-request-reviewer[bot]",
            "id": 175728472,
            "type": "User",
        }
        with self.assertRaises(CheckValidationError):
            _validate_independent_approval(
                [valid_pr()], {81: [review]}, SHA, OWNER, PR_NUMBER, BASE_SHA
            )

    @patch("tools.verify_required_checks._request_json")
    def test_workflow_fingerprint_fetch_uses_protected_main_and_merge_commit(self, request_json):
        import base64

        def ref():
            return {"ref": "refs/heads/main", "object": {"type": "commit", "sha": BASE_SHA}}

        pr = {
            "number": 81,
            "state": "open",
            "merged": False,
            "user": {"login": "repo-owner", "id": 1},
            "head": {"sha": SHA, "repo": {"id": TRUSTED_REPOSITORY_ID, "full_name": TRUSTED_REPOSITORY}},
            "base": {"ref": "main", "sha": BASE_SHA, "repo": {"id": TRUSTED_REPOSITORY_ID, "full_name": TRUSTED_REPOSITORY}},
            "merge_commit_sha": MERGE_SHA,
        }
        merge_commit = {
            "sha": MERGE_SHA,
            "parents": [{"sha": BASE_SHA}, {"sha": SHA}],
            "commit": {"tree": {"sha": "f" * 40}},
        }

        def content(path):
            return {
                "path": path,
                "encoding": "base64",
                "sha": "1" * 40,
                "content": base64.b64encode(b"trusted workflow bytes").decode("ascii"),
            }

        paths = list(dict.fromkeys(path for _wid, path in REQUIRED_WORKFLOW_SOURCES.values()))
        responses = [ref(), pr, merge_commit]
        for path in paths:
            responses.extend([content(path), content(path)])
        responses.extend([pr, ref()])
        request_json.side_effect = responses
        protected_sha, fingerprints = fetch_workflow_content_fingerprints(81, SHA, "token")
        self.assertEqual(protected_sha, BASE_SHA)
        for path in paths:
            self.assertEqual(fingerprints[path]["protected_sha256"], fingerprints[path]["merge_sha256"])
        urls = [call.args[0] for call in request_json.call_args_list]
        self.assertTrue(any(f"ref={BASE_SHA}" in url for url in urls))
        self.assertTrue(any(f"ref={MERGE_SHA}" in url for url in urls))
        self.assertFalse(any(f"ref={SHA}" in url for url in urls))

    @patch("tools.verify_required_checks._request_json")
    def test_missing_workflow_content_api_data_fails_closed(self, request_json):
        request_json.return_value = {}
        with self.assertRaises(CheckValidationError):
            fetch_workflow_content_fingerprints(81, SHA, "token")

    @patch("tools.verify_required_checks._request_json")
    def test_github_api_failure_while_fetching_workflow_fingerprint_fails_closed(self, request_json):
        request_json.side_effect = CheckValidationError("API unavailable")
        with self.assertRaises(CheckValidationError):
            fetch_workflow_content_fingerprints(81, SHA, "token")


if __name__ == "__main__":
    unittest.main()
