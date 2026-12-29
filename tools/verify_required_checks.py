#!/usr/bin/env python3
"""Verify live Ruleset checks and an independent exact-SHA PR approval."""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from tools.benchmark_execution_authorization import TRUSTED_REPOSITORY, SHA_RE


REQUIRED_RULESET_ID = 30610450
REQUIRED_INTEGRATION_ID = 15368
REQUIRED_CHECKS = (
    "Validate Python 3.11",
    "Validate Python 3.12",
    "Browser integration and evidence (Python 3.12)",
    "Build PyChess APK and test on Android emulator",
)

# Workflow identities and paths read from the live Actions API for this repo.
# Check names and the shared GitHub Actions app ID are not sufficient proof.
TRUSTED_REPOSITORY_ID = 1488040509
REQUIRED_WORKFLOW_SOURCES = {
    "Validate Python 3.11": (445295036, ".github/workflows/educational-arrows-mvp.yml"),
    "Validate Python 3.12": (445295036, ".github/workflows/educational-arrows-mvp.yml"),
    "Browser integration and evidence (Python 3.12)": (
        445295036,
        ".github/workflows/educational-arrows-mvp.yml",
    ),
    "Build PyChess APK and test on Android emulator": (
        446603194,
        ".github/workflows/android-apk.yml",
    ),
}


@dataclass(frozen=True)
class CheckResult:
    name: str
    check_run_id: int | None
    status: str
    conclusion: str
    app_id: int | None
    workflow_id: int | None
    workflow_path: str | None


class CheckValidationError(RuntimeError):
    pass


def _request_json(url: str, token: str = "", *, timeout: int = 20) -> Any:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "PyChess-trusted-TT-SEE-verifier",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(url, headers=headers)
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, ValueError) as exc:
        raise CheckValidationError(f"GitHub API read failed for {url}: {exc}") from exc


def validate_required_ruleset(ruleset: dict[str, Any]) -> None:
    """Fail closed unless the live active main Ruleset matches reviewed policy."""
    if ruleset.get("id") != REQUIRED_RULESET_ID:
        raise CheckValidationError("Expected Ruleset ID is not present.")
    if ruleset.get("enforcement") != "active" or ruleset.get("target") != "branch":
        raise CheckValidationError("Expected main Ruleset is not actively enforced.")

    conditions = ruleset.get("conditions") or {}
    ref_names = (conditions.get("ref_name") or {})
    included = ref_names.get("include") or []
    excluded = ref_names.get("exclude") or []
    if "refs/heads/main" not in included or "refs/heads/main" in excluded:
        raise CheckValidationError("Ruleset does not unambiguously protect refs/heads/main.")

    if ruleset.get("bypass_actors") != []:
        raise CheckValidationError("Ruleset has bypass actors; measurement source trust is not established.")

    rules = ruleset.get("rules") or []
    required_rules = [rule for rule in rules if rule.get("type") == "required_status_checks"]
    if len(required_rules) != 1:
        raise CheckValidationError("Ruleset must contain exactly one required-status-check rule.")

    parameters = required_rules[0].get("parameters") or {}
    if parameters.get("strict_required_status_checks_policy") is not True:
        raise CheckValidationError("Strict required-status-check policy is not enabled.")

    expected = {(name, REQUIRED_INTEGRATION_ID) for name in REQUIRED_CHECKS}
    actual = {
        (item.get("context"), item.get("integration_id"))
        for item in parameters.get("required_status_checks", [])
    }
    if actual != expected:
        raise CheckValidationError(
            "Live Ruleset contexts or GitHub Actions integration IDs differ from the reviewed required-check set."
        )


def fetch_required_ruleset(*, timeout: int = 20) -> dict[str, Any]:
    """Read the live Ruleset and fail closed if it cannot be inspected."""
    url = (
        f"https://api.github.com/repos/{TRUSTED_REPOSITORY}/rulesets/"
        f"{REQUIRED_RULESET_ID}?includes_parents=true"
    )
    payload = _request_json(url, timeout=timeout)
    if not isinstance(payload, dict):
        raise CheckValidationError("GitHub returned an invalid Ruleset document.")
    return payload


def _latest_check(checks: list[dict[str, Any]]) -> dict[str, Any]:
    """Choose newest attempt so an older success cannot hide a newer failure."""
    for check in checks:
        if not isinstance(check.get("id"), int) or isinstance(check.get("id"), bool):
            raise CheckValidationError("A matching check run has no valid numeric ID.")
    return max(
        checks,
        key=lambda check: (
            str(check.get("started_at") or check.get("created_at") or ""),
            check["id"],
        ),
    )


def _trusted_workflow_run_for_check(
    check_run: dict[str, Any],
    workflow_runs: list[dict[str, Any]],
    check_name: str,
    target_sha: str,
) -> dict[str, Any] | None:
    """Bind a check run to the exact approved Actions workflow run and PR."""
    expected_source = REQUIRED_WORKFLOW_SOURCES.get(check_name)
    if expected_source is None:
        return None

    check_suite = check_run.get("check_suite")
    if not isinstance(check_suite, dict):
        return None
    check_suite_id = check_suite.get("id")
    if not isinstance(check_suite_id, int) or isinstance(check_suite_id, bool):
        return None

    matching_runs = [
        run for run in workflow_runs
        if isinstance(run, dict) and run.get("check_suite_id") == check_suite_id
    ]
    if len(matching_runs) != 1:
        return None

    run = matching_runs[0]
    expected_workflow_id, expected_path = expected_source
    repository = run.get("repository")
    if not isinstance(repository, dict):
        return None
    try:
        repository_id = int(repository.get("id"))
    except (TypeError, ValueError):
        return None

    if (
        run.get("workflow_id") != expected_workflow_id
        or run.get("path") != expected_path
        or str(run.get("head_sha") or "").lower() != target_sha.lower()
        or run.get("event") != "pull_request"
        or run.get("status") != "completed"
        or run.get("conclusion") != "success"
        or repository_id != TRUSTED_REPOSITORY_ID
        or not isinstance(run.get("id"), int)
    ):
        return None

    pull_requests = run.get("pull_requests")
    if not isinstance(pull_requests, list):
        return None
    for pr in pull_requests:
        if not isinstance(pr, dict):
            continue
        head = pr.get("head") or {}
        base = pr.get("base") or {}
        head_repo = head.get("repo") or {}
        base_repo = base.get("repo") or {}
        if (
            str(head.get("sha") or "").lower() == target_sha.lower()
            and base.get("ref") == "main"
            and head_repo.get("id") == TRUSTED_REPOSITORY_ID
            and base_repo.get("id") == TRUSTED_REPOSITORY_ID
        ):
            return run
    return None


def evaluate_required_checks(
    check_runs: list[dict[str, Any]],
    workflow_runs: list[dict[str, Any]],
    target_sha: str,
) -> list[CheckResult]:
    """Require successful checks from approved workflows on the exact target SHA."""
    if not SHA_RE.fullmatch(target_sha or ""):
        raise CheckValidationError("Target SHA must be a full 40-character commit SHA.")
    if not isinstance(check_runs, list) or not isinstance(workflow_runs, list):
        raise CheckValidationError("Check-run and workflow-run evidence must both be complete lists.")

    results: list[CheckResult] = []
    failures: list[str] = []
    for name in REQUIRED_CHECKS:
        candidates = [
            check for check in check_runs
            if isinstance(check, dict)
            and check.get("name") == name
            and str(check.get("head_sha") or "").lower() == target_sha.lower()
            and (check.get("app") or {}).get("id") == REQUIRED_INTEGRATION_ID
        ]
        workflow_id, workflow_path = REQUIRED_WORKFLOW_SOURCES[name]
        if not candidates:
            results.append(CheckResult(name, None, "missing", "missing", None, workflow_id, workflow_path))
            failures.append(
                f"{name}: no check run from GitHub Actions integration "
                f"{REQUIRED_INTEGRATION_ID} bound to target SHA {target_sha}"
            )
            continue

        # Select newest same-name check before trusting its source. A newer
        # spoofed, ambiguous, stale, or failed run must not be hidden by old success.
        latest = _latest_check(candidates)
        run_id = latest["id"]
        app_id = int((latest.get("app") or {}).get("id") or 0)
        if _trusted_workflow_run_for_check(latest, workflow_runs, name, target_sha) is None:
            results.append(
                CheckResult(name, run_id, "untrusted", "unverified", app_id, workflow_id, workflow_path)
            )
            failures.append(
                f"{name}: newest matching check run id={run_id} is not provably from "
                f"approved workflow ID {workflow_id} ({workflow_path}) on this exact PR head"
            )
            continue

        status = str(latest.get("status") or "unknown").lower()
        conclusion = str(latest.get("conclusion") or "none").lower()
        results.append(
            CheckResult(name, run_id, status, conclusion, app_id, workflow_id, workflow_path)
        )
        if status != "completed" or conclusion != "success":
            failures.append(
                f"{name}: newest approved-workflow check run id={run_id} is "
                f"{status}/{conclusion}, not completed/success"
            )

    if failures:
        raise CheckValidationError("; ".join(failures))
    return results

def fetch_check_runs(
    repository: str, target_sha: str, token: str, *, timeout: int = 20
) -> list[dict[str, Any]]:
    """Fetch every check-run page for the exact target SHA."""
    if repository.casefold() != TRUSTED_REPOSITORY.casefold():
        raise CheckValidationError("Refusing to query check runs for an untrusted repository.")
    if not SHA_RE.fullmatch(target_sha or ""):
        raise CheckValidationError("Target SHA must be a full 40-character commit SHA.")
    if not token:
        raise CheckValidationError("A GitHub token with checks:read permission is required.")

    results: list[dict[str, Any]] = []
    page = 1
    while page <= 50:
        query = urlencode({"per_page": 100, "page": page})
        url = (
            f"https://api.github.com/repos/{TRUSTED_REPOSITORY}/commits/"
            f"{target_sha}/check-runs?{query}"
        )
        payload = _request_json(url, token, timeout=timeout)
        if not isinstance(payload, dict) or not isinstance(payload.get("check_runs"), list):
            raise CheckValidationError("GitHub check-runs response has no check_runs array.")
        results.extend(payload["check_runs"])
        total_count = payload.get("total_count")
        if not isinstance(total_count, int):
            raise CheckValidationError("GitHub check-runs response has no valid total_count.")
        if len(results) > total_count:
            raise CheckValidationError("GitHub check-run pagination returned more than total_count.")
        if len(results) == total_count:
            return results
        if not payload["check_runs"]:
            raise CheckValidationError("GitHub check-run pagination ended before total_count was reached.")
        page += 1
    raise CheckValidationError("Check-run pagination exceeded 50 pages; refusing to proceed.")


def fetch_workflow_runs(
    repository: str, target_sha: str, *, timeout: int = 20
) -> list[dict[str, Any]]:
    """Fetch all public Actions workflow runs for the exact SHA, without extra token scope."""
    if repository.casefold() != TRUSTED_REPOSITORY.casefold():
        raise CheckValidationError("Refusing to query workflow runs for an untrusted repository.")
    if not SHA_RE.fullmatch(target_sha or ""):
        raise CheckValidationError("Target SHA must be a full 40-character commit SHA.")

    # This repository is public. The Actions list-runs endpoint permits anonymous
    # reads, so do not expand GITHUB_TOKEN permissions merely to inspect provenance.
    results: list[dict[str, Any]] = []
    for page in range(1, 51):
        query = urlencode({"head_sha": target_sha, "per_page": 100, "page": page})
        url = f"https://api.github.com/repos/{TRUSTED_REPOSITORY}/actions/runs?{query}"
        payload = _request_json(url, timeout=timeout)
        if not isinstance(payload, dict) or not isinstance(payload.get("workflow_runs"), list):
            raise CheckValidationError("GitHub workflow-runs response has no workflow_runs array.")
        total_count = payload.get("total_count")
        if not isinstance(total_count, int):
            raise CheckValidationError("GitHub workflow-runs response has no valid total_count.")
        results.extend(payload["workflow_runs"])
        if len(results) > total_count:
            raise CheckValidationError("GitHub workflow-runs pagination returned more than total_count.")
        if len(results) == total_count:
            return results
        if not payload["workflow_runs"]:
            raise CheckValidationError("GitHub workflow-runs pagination ended before total_count was reached.")
    raise CheckValidationError("Workflow-run pagination exceeded 50 pages; refusing to proceed.")


def fetch_associated_pull_requests(
    target_sha: str, token: str, *, timeout: int = 20
) -> list[dict[str, Any]]:
    """Find PRs containing the exact target commit."""
    if not SHA_RE.fullmatch(target_sha or ""):
        raise CheckValidationError("Target SHA must be a full 40-character commit SHA.")
    results: list[dict[str, Any]] = []
    for page in range(1, 51):
        query = urlencode({"per_page": 100, "page": page})
        url = (
            f"https://api.github.com/repos/{TRUSTED_REPOSITORY}/commits/"
            f"{target_sha}/pulls?{query}"
        )
        payload = _request_json(url, token, timeout=timeout)
        if not isinstance(payload, list):
            raise CheckValidationError("GitHub associated-pull-requests response is invalid.")
        results.extend(payload)
        if len(payload) < 100:
            return results
    raise CheckValidationError("Associated PR pagination exceeded 50 pages; refusing to proceed.")


def fetch_pull_request_reviews(
    pr_number: int, token: str, *, timeout: int = 20
) -> list[dict[str, Any]]:
    """Fetch all review submissions; never ignore a later change request."""
    results: list[dict[str, Any]] = []
    for page in range(1, 51):
        query = urlencode({"per_page": 100, "page": page})
        url = (
            f"https://api.github.com/repos/{TRUSTED_REPOSITORY}/pulls/"
            f"{pr_number}/reviews?{query}"
        )
        payload = _request_json(url, token, timeout=timeout)
        if not isinstance(payload, list):
            raise CheckValidationError(f"GitHub returned invalid review data for PR #{pr_number}.")
        results.extend(payload)
        if len(payload) < 100:
            return results
    raise CheckValidationError(
        f"Review pagination for PR #{pr_number} exceeded 50 pages; refusing to proceed."
    )


def validate_independent_approval(
    pull_requests: list[dict[str, Any]],
    reviews_by_pr: dict[int, list[dict[str, Any]]],
    target_sha: str,
    repository_owner: str,
) -> tuple[int, str]:
    """Require an independent exact-SHA approval and no current change requests."""
    candidates = [
        pr for pr in pull_requests
        if str((pr.get("head") or {}).get("sha") or "").lower() == target_sha.lower()
        and str((pr.get("base") or {}).get("ref") or "") == "main"
        and (
            str(pr.get("state") or "").lower() == "open"
            or pr.get("merged") is True
            or bool(pr.get("merged_at"))
        )
    ]
    if not candidates:
        raise CheckValidationError("No open or merged PR targeting main has this exact target SHA.")

    independent_approval: tuple[int, str] | None = None
    any_current_change_request = False
    for pr in candidates:
        number = int(pr.get("number") or 0)
        author = str((pr.get("user") or {}).get("login") or "")
        latest_by_reviewer: dict[str, dict[str, Any]] = {}
        for review in reviews_by_pr.get(number, []):
            reviewer = str((review.get("user") or {}).get("login") or "")
            reviewer_type = str((review.get("user") or {}).get("type") or "")
            review_sha = str(review.get("commit_id") or "").lower()
            if (
                not reviewer
                or reviewer_type.casefold() != "user"
                or review_sha != target_sha.lower()
            ):
                continue
            prior = latest_by_reviewer.get(reviewer.casefold())
            timestamp = str(review.get("submitted_at") or "")
            prior_timestamp = str((prior or {}).get("submitted_at") or "")
            if prior is None or (timestamp, int(review.get("id") or 0)) > (
                prior_timestamp,
                int(prior.get("id") or 0),
            ):
                latest_by_reviewer[reviewer.casefold()] = review

        if any(
            str(review.get("state") or "").upper() == "CHANGES_REQUESTED"
            for review in latest_by_reviewer.values()
        ):
            any_current_change_request = True

        if independent_approval is None:
            for reviewer, review in latest_by_reviewer.items():
                if (
                    reviewer != author.casefold()
                    and reviewer != repository_owner.casefold()
                    and str(review.get("state") or "").upper() == "APPROVED"
                ):
                    independent_approval = (
                        number, str((review.get("user") or {}).get("login") or reviewer)
                    )
                    break

    if any_current_change_request:
        raise CheckValidationError(
            "At least one current human CHANGES_REQUESTED review is bound to this exact target SHA. "
            "Every associated PR must be free of current change requests before measurement."
        )
    if independent_approval is not None:
        return independent_approval
    raise CheckValidationError(
        "No current independent human APPROVED review is bound to this exact target SHA. "
        "The PR author and repository owner cannot count as independent approvers; "
        "bots and stale-SHA reviews do not count."
    )

def fetch_independent_approval(
    target_sha: str, repository_owner: str, token: str, *, timeout: int = 20
) -> tuple[int, str]:
    prs = fetch_associated_pull_requests(target_sha, token, timeout=timeout)
    reviews_by_pr: dict[int, list[dict[str, Any]]] = {}
    for pr in prs:
        number = int(pr.get("number") or 0)
        reviews_by_pr[number] = fetch_pull_request_reviews(
            number, token, timeout=timeout
        )
    return validate_independent_approval(prs, reviews_by_pr, target_sha, repository_owner)


def main() -> int:
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    target_sha = os.environ.get("TARGET_SHA", "")
    repository_owner = os.environ.get("REPOSITORY_OWNER", "")
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN", "")

    try:
        validate_required_ruleset(fetch_required_ruleset())
        runs = fetch_check_runs(repository, target_sha, token)
        workflow_runs = fetch_workflow_runs(repository, target_sha)
        results = evaluate_required_checks(runs, workflow_runs, target_sha)
        pr_number, reviewer = fetch_independent_approval(
            target_sha, repository_owner, token
        )
    except CheckValidationError as exc:
        print(f"Required CI/review verification DENIED: {exc}", file=sys.stderr)
        return 1

    lines = [
        f"CI and independent review verified for exact target SHA {target_sha.lower()}:",
        "| Required check | Check Run ID | Workflow ID | Workflow path | Status | Conclusion | App ID |",
        "|---|---:|---:|---|---|---|---:|",
    ]
    for result in results:
        lines.append(
            f"| {result.name} | {result.check_run_id} | {result.workflow_id} | "
            f"{result.workflow_path} | {result.status} | {result.conclusion} | {result.app_id} |"
        )
    lines.extend([
        "",
        f"Independent approval: PR #{pr_number}, reviewer @{reviewer}, exact target SHA {target_sha.lower()}.",
        f"Live Ruleset verified: ID {REQUIRED_RULESET_ID}, active on refs/heads/main, strict checks enabled, no bypass actors.",
    ])

    report = "\n".join(lines) + "\n"
    print(report, end="")
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as stream:
            stream.write(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
