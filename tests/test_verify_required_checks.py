import unittest

from tools.verify_required_checks import (
    CheckValidationError,
    REQUIRED_CHECKS,
    evaluate_required_checks,
)


SHA = "b" * 40


def successful_runs(sha=SHA):
    return [
        {
            "id": 1000 + index,
            "name": name,
            "head_sha": sha,
            "status": "completed",
            "conclusion": "success",
            "started_at": f"2026-12-29T05:{index:02d}:00Z",
        }
        for index, name in enumerate(REQUIRED_CHECKS, start=1)
    ]


class RequiredCheckVerificationTests(unittest.TestCase):
    def test_all_four_required_checks_pass_on_exact_target_sha(self):
        results = evaluate_required_checks(successful_runs(), SHA)
        self.assertEqual(len(results), 4)
        self.assertTrue(all(row.status == "completed" and row.conclusion == "success" for row in results))

    def test_missing_required_check_fails_closed(self):
        runs = successful_runs()
        runs.pop()
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(runs, SHA)

    def test_skipped_required_check_is_not_a_pass(self):
        runs = successful_runs()
        runs[0]["conclusion"] = "skipped"
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(runs, SHA)

    def test_in_progress_required_check_is_not_a_pass(self):
        runs = successful_runs()
        runs[1]["status"] = "in_progress"
        runs[1]["conclusion"] = None
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(runs, SHA)

    def test_failure_required_check_is_not_a_pass(self):
        runs = successful_runs()
        runs[2]["conclusion"] = "failure"
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(runs, SHA)

    def test_check_for_another_sha_is_not_accepted(self):
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(successful_runs(sha="c" * 40), SHA)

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
            evaluate_required_checks(runs, SHA)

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
            evaluate_required_checks(runs, SHA)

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
        results = evaluate_required_checks(runs, SHA)
        self.assertEqual(results[0].check_run_id, runs[0]["id"])

    def test_malformed_target_sha_fails_closed(self):
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks(successful_runs(), "1234")

    def test_no_check_runs_fails_closed(self):
        with self.assertRaises(CheckValidationError):
            evaluate_required_checks([], SHA)


if __name__ == "__main__":
    unittest.main()
