#!/usr/bin/env python3
"""Verify live Ruleset checks and an independent exact-SHA PR approval."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from tools.benchmark_execution_authorization import TRUSTED_REPOSITORY, SHA_RE


REQUIRED_RULESET_ID = 30610450
COPILOT_REVIEWER_LOGIN = "copilot-pull-request-reviewer[bot]"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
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
    review_rules = [rule for rule in rules if rule.get("type") == "pull_request"]
    if len(review_rules) != 1:
        raise CheckValidationError("Ruleset must contain exactly one pull-request review rule.")
    review_count = (review_rules[0].get("parameters") or {}).get("required_approving_review_count")
    if not isinstance(review_count, int) or isinstance(review_count, bool) or review_count < 0:
        raise CheckValidationError("Ruleset approving-review count is missing or malformed.")
    # Exact-PR/exact-SHA approval is verified separately from the live review API.
    # Do not require a duplicate Ruleset approval threshold that the repository does not use.
    required_rules = [rule for rule in rules if rule.get("type") == "required_status_checks"]
    if len(required_rules) != 1:
        raise CheckValidationError("Ruleset must contain exactly one required-status-check rule.")

    parameters = required_rules[0].get("parameters") or {}
    if parameters.get("strict_required_status_checks_policy") is not True:
        raise CheckValidationError("Strict required-status-check policy is not enabled.")

    required_status_checks = parameters.get("required_status_checks")
    if not isinstance(required_status_checks, list) or len(required_status_checks) != len(REQUIRED_CHECKS):
        raise CheckValidationError("Required-check Ruleset entries are missing, duplicated, or malformed.")
    expected = {(name, REQUIRED_INTEGRATION_ID) for name in REQUIRED_CHECKS}
    actual = {
        (item.get("context"), item.get("integration_id"))
        for item in required_status_checks if isinstance(item, dict)
    }
    if len(actual) != len(required_status_checks) or actual != expected:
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
    ids = []
    for check in checks:
        if not isinstance(check.get("id"), int) or isinstance(check.get("id"), bool):
            raise CheckValidationError("A matching check run has no valid numeric ID.")
        ids.append(check["id"])
    if len(ids) != len(set(ids)):
        raise CheckValidationError("GitHub returned duplicate matching check-run IDs.")
    return max(
        checks,
        key=lambda check: (
            str(check.get("started_at") or check.get("created_at") or ""),
            check["id"],
        ),
    )


def parse_pr_number(value: str | int) -> int:
    """Require an explicit positive PR number; never infer one from a shared SHA."""
    if isinstance(value, bool):
        raise CheckValidationError("PR_NUMBER must be an explicit positive integer.")
    if isinstance(value, int):
        number = value
    elif isinstance(value, str) and re.fullmatch(r"[1-9][0-9]*", value):
        number = int(value)
    else:
        raise CheckValidationError("PR_NUMBER is missing or malformed.")
    if number < 1:
        raise CheckValidationError("PR_NUMBER must be positive.")
    return number


def _trusted_repository_object(repository: Any) -> bool:
    return (
        isinstance(repository, dict)
        and repository.get("id") == TRUSTED_REPOSITORY_ID
        and str(repository.get("full_name") or "").casefold() == TRUSTED_REPOSITORY.casefold()
    )


def fetch_protected_main_sha(token: str = "", *, timeout: int = 20) -> str:
    """Read protected main directly from GitHub; never accept a branch-supplied digest."""
    payload = _request_json(
        f"https://api.github.com/repos/{TRUSTED_REPOSITORY}/git/ref/heads/main",
        token, timeout=timeout,
    )
    if (
        not isinstance(payload, dict)
        or payload.get("ref") != "refs/heads/main"
        or not isinstance(payload.get("object"), dict)
        or payload["object"].get("type") != "commit"
    ):
        raise CheckValidationError("GitHub did not return the protected main commit ref.")
    sha = str(payload["object"].get("sha") or "").lower()
    if not SHA_RE.fullmatch(sha):
        raise CheckValidationError("Protected main ref has no valid commit SHA.")
    return sha


def _validate_target_pr_metadata(
    pr: dict[str, Any], expected_pr_number: int, target_sha: str, protected_main_sha: str
) -> None:
    if pr.get("number") != expected_pr_number:
        raise CheckValidationError("GitHub PR metadata number does not match PR_NUMBER.")
    author = pr.get("user")
    if (
        not isinstance(author, dict)
        or not isinstance(author.get("login"), str)
        or not author.get("login")
        or not isinstance(author.get("id"), int)
        or isinstance(author.get("id"), bool)
        or author.get("id") < 1
    ):
        raise CheckValidationError("GitHub PR author identity is missing or malformed.")
    state = str(pr.get("state") or "").lower()
    if state not in {"open", "closed"} or (
        state == "closed" and not (pr.get("merged") is True or bool(pr.get("merged_at")))
    ):
        raise CheckValidationError("PR is closed-unmerged or has invalid state metadata.")
    head, base = pr.get("head"), pr.get("base")
    if not isinstance(head, dict) or not isinstance(base, dict):
        raise CheckValidationError("GitHub PR head/base metadata is incomplete.")
    if (
        str(head.get("sha") or "").lower() != target_sha.lower()
        or str(base.get("ref") or "") != "main"
        or str(base.get("sha") or "").lower() != protected_main_sha.lower()
        or not _trusted_repository_object(head.get("repo"))
        or not _trusted_repository_object(base.get("repo"))
    ):
        raise CheckValidationError("PR number, repository, head SHA, or protected main base SHA is inconsistent.")


def _fetch_workflow_file_sha256(path: str, ref: str, token: str, *, timeout: int = 20) -> str:
    """Hash exact GitHub Contents API bytes rather than a PR-provided fingerprint."""
    url = (
        f"https://api.github.com/repos/{TRUSTED_REPOSITORY}/contents/"
        f"{quote(path, safe='/')}?{urlencode({'ref': ref})}"
    )
    payload = _request_json(url, token, timeout=timeout)
    if (
        not isinstance(payload, dict)
        or payload.get("path") != path
        or payload.get("encoding") != "base64"
        or not isinstance(payload.get("content"), str)
        or not SHA_RE.fullmatch(str(payload.get("sha") or ""))
    ):
        raise CheckValidationError(f"GitHub workflow contents are missing or malformed: {path}@{ref}.")
    try:
        raw = base64.b64decode("".join(payload["content"].split()), validate=True)
    except (ValueError, TypeError) as exc:
        raise CheckValidationError(f"GitHub workflow contents are not valid base64: {path}@{ref}.") from exc
    return hashlib.sha256(raw).hexdigest()


def fetch_workflow_content_fingerprints(
    expected_pr_number: int, target_sha: str, token: str, *, timeout: int = 20
) -> tuple[str, dict[str, dict[str, str]]]:
    """Hash workflow bytes from protected base and GitHub's exact PR merge tree.

    pull_request runs use GitHub's merge branch. The helper validates the GitHub
    PR record, live protected-main ref, merge-commit parents, and workflow bytes.
    No workflow digest is accepted from the target branch or environment.
    """
    pr_number = parse_pr_number(expected_pr_number)
    if not SHA_RE.fullmatch(target_sha or ""):
        raise CheckValidationError("Target SHA must be a full 40-character commit SHA.")
    target_sha = target_sha.lower()
    protected_main_sha = fetch_protected_main_sha(token, timeout=timeout)

    pr_url = f"https://api.github.com/repos/{TRUSTED_REPOSITORY}/pulls/{pr_number}"
    pr = _request_json(pr_url, token, timeout=timeout)
    if not isinstance(pr, dict):
        raise CheckValidationError("GitHub returned invalid target PR metadata.")
    _validate_target_pr_metadata(pr, pr_number, target_sha, protected_main_sha)

    merge_sha = str(pr.get("merge_commit_sha") or "").lower()
    if not SHA_RE.fullmatch(merge_sha):
        raise CheckValidationError("GitHub did not provide a valid PR test-merge commit SHA.")
    merge_commit = _request_json(
        f"https://api.github.com/repos/{TRUSTED_REPOSITORY}/commits/{merge_sha}",
        token, timeout=timeout,
    )
    if not isinstance(merge_commit, dict) or str(merge_commit.get("sha") or "").lower() != merge_sha:
        raise CheckValidationError("GitHub PR merge-commit object is missing or inconsistent.")
    parents = merge_commit.get("parents")
    parent_shas = [
        str(parent.get("sha") or "").lower()
        for parent in parents if isinstance(parent, dict)
    ] if isinstance(parents, list) else []
    base_sha = str((pr.get("base") or {}).get("sha") or "").lower()
    head_sha = str((pr.get("head") or {}).get("sha") or "").lower()
    tree = (merge_commit.get("commit") or {}).get("tree") or {}
    if (
        parent_shas != [base_sha, head_sha]
        or base_sha != protected_main_sha
        or head_sha != target_sha
        or not SHA_RE.fullmatch(str(tree.get("sha") or ""))
    ):
        raise CheckValidationError("PR merge commit does not prove the exact protected-base/target-head pair.")

    paths = tuple(dict.fromkeys(path for _, path in REQUIRED_WORKFLOW_SOURCES.values()))
    evidence: dict[str, dict[str, str]] = {}
    for path in paths:
        protected_digest = _fetch_workflow_file_sha256(path, protected_main_sha, token, timeout=timeout)
        merge_digest = _fetch_workflow_file_sha256(path, merge_sha, token, timeout=timeout)
        evidence[path] = {
            "protected_base_sha": protected_main_sha,
            "target_head_sha": target_sha,
            "merge_commit_sha": merge_sha,
            "protected_sha256": protected_digest,
            "merge_sha256": merge_digest,
        }

    # Detect a target/main movement while reading evidence from multiple API endpoints.
    pr_after = _request_json(pr_url, token, timeout=timeout)
    if (
        not isinstance(pr_after, dict)
        or str((pr_after.get("head") or {}).get("sha") or "").lower() != target_sha
        or str((pr_after.get("base") or {}).get("sha") or "").lower() != protected_main_sha
        or str(pr_after.get("merge_commit_sha") or "").lower() != merge_sha
        or fetch_protected_main_sha(token, timeout=timeout) != protected_main_sha
    ):
        raise CheckValidationError("PR or protected main moved during workflow-provenance verification.")
    return protected_main_sha, evidence


def _trusted_workflow_run_for_check(
    check_run: dict[str, Any],
    workflow_runs: list[dict[str, Any]],
    check_name: str,
    target_sha: str,
    expected_pr_number: int,
    protected_main_sha: str,
    workflow_fingerprints: dict[str, dict[str, str]],
) -> dict[str, Any] | None:
    """Bind a check to exact PR, suite, workflow identity and protected workflow bytes."""
    expected_source = REQUIRED_WORKFLOW_SOURCES.get(check_name)
    if expected_source is None:
        return None
    check_suite = check_run.get("check_suite")
    if not isinstance(check_suite, dict):
        return None
    suite_id = check_suite.get("id")
    suite_head_sha = str(check_suite.get("head_sha") or "").lower()
    if (
        not isinstance(suite_id, int)
        or isinstance(suite_id, bool)
        or not SHA_RE.fullmatch(suite_head_sha)
        or suite_head_sha != target_sha.lower()
    ):
        return None
    matches = [
        run for run in workflow_runs
        if isinstance(run, dict) and run.get("check_suite_id") == suite_id
    ]
    if len(matches) != 1:
        return None

    run = matches[0]
    workflow_id, workflow_path = expected_source
    attempt = run.get("run_attempt")
    workflow_sha = str(run.get("workflow_sha") or "").lower()
    if (
        not SHA_RE.fullmatch(workflow_sha)
        or workflow_sha not in {
            str((workflow_fingerprints.get(workflow_path) or {}).get("protected_base_sha") or "").lower(),
            str((workflow_fingerprints.get(workflow_path) or {}).get("merge_commit_sha") or "").lower(),
        }
        or not _trusted_repository_object(run.get("repository"))
        or run.get("workflow_id") != workflow_id
        or run.get("path") != workflow_path
        or str(run.get("head_sha") or "").lower() != target_sha.lower()
        or run.get("event") != "pull_request"
        or run.get("status") != "completed"
        or run.get("conclusion") != "success"
        or not isinstance(run.get("id"), int)
        or not isinstance(attempt, int)
        or isinstance(attempt, bool)
        or attempt < 1
    ):
        return None
    # Unmanifested reusable workflows are not part of this trust policy.
    referenced = run.get("referenced_workflows")
    if not isinstance(referenced, list) or referenced:
        return None

    prs = run.get("pull_requests")
    if not isinstance(prs, list) or len(prs) != 1:
        return None
    pr = prs[0]
    if not isinstance(pr, dict) or pr.get("number") != expected_pr_number:
        return None
    head, base = pr.get("head") or {}, pr.get("base") or {}
    if (
        str(head.get("sha") or "").lower() != target_sha.lower()
        or str(base.get("ref") or "") != "main"
        or str(base.get("sha") or "").lower() != protected_main_sha.lower()
        or not _trusted_repository_object(head.get("repo"))
        or not _trusted_repository_object(base.get("repo"))
    ):
        return None

    fingerprint = workflow_fingerprints.get(workflow_path)
    if not isinstance(fingerprint, dict):
        return None
    if (
        str(fingerprint.get("protected_base_sha") or "").lower() != protected_main_sha.lower()
        or str(fingerprint.get("target_head_sha") or "").lower() != target_sha.lower()
        or workflow_sha not in {
            str(fingerprint.get("protected_base_sha") or "").lower(),
            str(fingerprint.get("merge_commit_sha") or "").lower(),
        }
        or not SHA_RE.fullmatch(str(fingerprint.get("merge_commit_sha") or ""))
        or not SHA256_RE.fullmatch(str(fingerprint.get("protected_sha256") or ""))
        or not SHA256_RE.fullmatch(str(fingerprint.get("merge_sha256") or ""))
        or fingerprint.get("protected_sha256") != fingerprint.get("merge_sha256")
    ):
        return None
    return run


def evaluate_required_checks(
    check_runs: list[dict[str, Any]],
    workflow_runs: list[dict[str, Any]],
    target_sha: str,
    expected_pr_number: int,
    protected_main_sha: str,
    workflow_fingerprints: dict[str, dict[str, str]],
) -> list[CheckResult]:
    """Require all four latest checks from trusted workflow bytes on the exact PR."""
    if not SHA_RE.fullmatch(target_sha or "") or not SHA_RE.fullmatch(protected_main_sha or ""):
        raise CheckValidationError("Target and protected-main SHAs must be full 40-character commit SHAs.")
    if not isinstance(expected_pr_number, int) or isinstance(expected_pr_number, bool) or expected_pr_number < 1:
        raise CheckValidationError("An explicit positive PR_NUMBER is required.")
    if not isinstance(check_runs, list) or not isinstance(workflow_runs, list) or not isinstance(workflow_fingerprints, dict):
        raise CheckValidationError("Check, workflow-run, and workflow-fingerprint evidence must be complete.")

    results: list[CheckResult] = []
    failures: list[str] = []
    for name in REQUIRED_CHECKS:
        candidates = [
            check for check in check_runs
            if isinstance(check, dict)
            and check.get("name") == name
            and str(check.get("head_sha") or "").lower() == target_sha.lower()
            and isinstance(check.get("app"), dict)
            and check["app"].get("id") == REQUIRED_INTEGRATION_ID
        ]
        workflow_id, workflow_path = REQUIRED_WORKFLOW_SOURCES[name]
        if not candidates:
            results.append(CheckResult(name, None, "missing", "missing", None, workflow_id, workflow_path))
            failures.append(f"{name}: no check run from required GitHub Actions app on target SHA.")
            continue

        # Pick newest attempt first; an old success cannot hide a newer failure or untrusted run.
        latest = _latest_check(candidates)
        run_id = latest["id"]
        app_id = latest["app"]["id"]
        if _trusted_workflow_run_for_check(
            latest, workflow_runs, name, target_sha, expected_pr_number,
            protected_main_sha, workflow_fingerprints,
        ) is None:
            results.append(CheckResult(name, run_id, "untrusted", "unverified", app_id, workflow_id, workflow_path))
            failures.append(
                f"{name}: latest check run {run_id} is not proven to use protected workflow bytes "
                f"for PR #{expected_pr_number} and this exact head."
            )
            continue

        status = str(latest.get("status") or "unknown").lower()
        conclusion = str(latest.get("conclusion") or "none").lower()
        results.append(CheckResult(name, run_id, status, conclusion, app_id, workflow_id, workflow_path))
        if status != "completed" or conclusion != "success":
            failures.append(f"{name}: latest trusted run {run_id} is {status}/{conclusion}, not completed/success.")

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
    expected_pr_number: int,
    expected_base_sha: str,
) -> tuple[int, str]:
    """Require an exact-PR approval; recognize only the GitHub-documented Copilot bot."""
    if not SHA_RE.fullmatch(target_sha or "") or not SHA_RE.fullmatch(expected_base_sha or ""):
        raise CheckValidationError("Target and PR base must be full commit SHAs.")
    if not isinstance(expected_pr_number, int) or isinstance(expected_pr_number, bool) or expected_pr_number < 1:
        raise CheckValidationError("An explicit positive PR_NUMBER is required.")
    if not isinstance(pull_requests, list) or not isinstance(reviews_by_pr, dict):
        raise CheckValidationError("GitHub PR/review evidence is missing or malformed.")

    candidates: dict[int, dict[str, Any]] = {}
    seen: set[int] = set()
    for pr in pull_requests:
        if not isinstance(pr, dict):
            raise CheckValidationError("GitHub returned a malformed associated-PR record.")
        number = pr.get("number")
        if not isinstance(number, int) or isinstance(number, bool) or number < 1:
            raise CheckValidationError("An associated PR has no valid number.")
        if number in seen:
            raise CheckValidationError(f"GitHub returned duplicate metadata for PR #{number}.")
        seen.add(number)
        head, base = pr.get("head"), pr.get("base")
        if not isinstance(head, dict) or not isinstance(base, dict):
            if number == expected_pr_number:
                raise CheckValidationError("Requested PR has incomplete head/base metadata.")
            continue
        if str(head.get("sha") or "").lower() != target_sha.lower() or str(base.get("ref") or "") != "main":
            continue
        if (
            str(base.get("sha") or "").lower() != expected_base_sha.lower()
            or not _trusted_repository_object(head.get("repo"))
            or not _trusted_repository_object(base.get("repo"))
        ):
            if number == expected_pr_number:
                raise CheckValidationError("Requested PR repository or base SHA is inconsistent.")
            continue
        state = str(pr.get("state") or "").lower()
        merged = pr.get("merged") is True or bool(pr.get("merged_at"))
        if state != "open" and not (state == "closed" and merged):
            if number == expected_pr_number:
                raise CheckValidationError("Requested PR is closed without a verified merge.")
            continue
        candidates[number] = pr

    if len([number for number in candidates if number == expected_pr_number]) != 1:
        raise CheckValidationError(
            f"Approval must belong to PR #{expected_pr_number} for this exact head and base."
        )

    approved: tuple[int, str] | None = None
    change_requested = False
    id_by_login: dict[str, int] = {}
    login_by_id: dict[int, str] = {}
    seen_review_ids: set[int] = set()
    for number, pr in candidates.items():
        reviews = reviews_by_pr.get(number)
        if not isinstance(reviews, list):
            raise CheckValidationError(f"Review data for associated PR #{number} is incomplete.")
        pr_author = pr.get("user")
        if (
            not isinstance(pr_author, dict)
            or not isinstance(pr_author.get("login"), str)
            or not pr_author.get("login")
            or not isinstance(pr_author.get("id"), int)
            or isinstance(pr_author.get("id"), bool)
            or pr_author.get("id") < 1
        ):
            raise CheckValidationError(f"GitHub PR author identity is incomplete for PR #{number}.")
        author = pr_author["login"].casefold()
        latest_by_reviewer: dict[int, dict[str, Any]] = {}
        for review in reviews:
            if not isinstance(review, dict) or not isinstance(review.get("user"), dict):
                raise CheckValidationError(f"Review on PR #{number} has incomplete reviewer metadata.")
            user = review["user"]
            reviewer = str(user.get("login") or "")
            login = reviewer.casefold()
            kind = str(user.get("type") or "").casefold()
            human = kind == "user" and login != COPILOT_REVIEWER_LOGIN
            copilot = kind == "bot" and login == COPILOT_REVIEWER_LOGIN
            if not human and not copilot:
                continue
            reviewer_id, review_id, submitted_at = user.get("id"), review.get("id"), review.get("submitted_at")
            if (
                not isinstance(reviewer_id, int) or isinstance(reviewer_id, bool) or reviewer_id < 1
                or not isinstance(review_id, int) or isinstance(review_id, bool) or review_id < 1
                or not isinstance(submitted_at, str) or not submitted_at
            ):
                raise CheckValidationError(f"GitHub reviewer identity/timestamp is incomplete on PR #{number}.")
            if review_id in seen_review_ids:
                raise CheckValidationError(f"GitHub returned duplicate review ID {review_id}.")
            seen_review_ids.add(review_id)
            old_id = id_by_login.setdefault(login, reviewer_id)
            old_login = login_by_id.setdefault(reviewer_id, login)
            if old_id != reviewer_id or old_login != login:
                raise CheckValidationError("Reviewer login and immutable account ID conflict.")
            review_state = str(review.get("state") or "").upper()
            if review_state not in {"APPROVED", "CHANGES_REQUESTED", "COMMENTED", "DISMISSED", "PENDING"}:
                raise CheckValidationError(f"GitHub review {review_id} has an unknown review state.")
            review_sha = str(review.get("commit_id") or "").lower()
            if not SHA_RE.fullmatch(review_sha):
                raise CheckValidationError(f"Review {review_id} on PR #{number} lacks a valid commit binding.")
            if review_sha != target_sha.lower():
                continue
            previous = latest_by_reviewer.get(reviewer_id)
            if previous is None or (submitted_at, review_id) > (
                str(previous.get("submitted_at") or ""), int(previous.get("id") or 0)
            ):
                latest_by_reviewer[reviewer_id] = review

        for review in latest_by_reviewer.values():
            state = str(review.get("state") or "").upper()
            reviewer = str((review.get("user") or {}).get("login") or "")
            reviewer_login = reviewer.casefold()
            if state == "CHANGES_REQUESTED":
                change_requested = True
            if (
                number == expected_pr_number and state == "APPROVED"
                and reviewer_login != author
                and reviewer_login != repository_owner.casefold()
            ):
                if approved is None:
                    approved = (number, reviewer)

    if change_requested:
        raise CheckValidationError("A current recognized human/Copilot CHANGES_REQUESTED review exists on this exact SHA.")
    if approved is not None:
        return approved
    raise CheckValidationError(
        f"No independent APPROVED human or exact GitHub Copilot bot review exists on PR #{expected_pr_number} "
        "for this exact SHA. COMMENT, unapproved bots, self-review, owner review, and stale-SHA reviews do not count."
    )


def fetch_independent_approval(
    target_sha: str,
    repository_owner: str,
    token: str,
    expected_pr_number: int,
    expected_base_sha: str,
    *,
    timeout: int = 20,
) -> tuple[int, str]:
    prs = fetch_associated_pull_requests(target_sha, token, timeout=timeout)
    reviews_by_pr: dict[int, list[dict[str, Any]]] = {}
    for pr in prs:
        if not isinstance(pr, dict) or not isinstance(pr.get("number"), int):
            raise CheckValidationError("GitHub associated-PR list contains incomplete metadata.")
        number = pr["number"]
        if number in reviews_by_pr:
            raise CheckValidationError(f"GitHub associated-PR list duplicated PR #{number}.")
        reviews_by_pr[number] = fetch_pull_request_reviews(number, token, timeout=timeout)
    return validate_independent_approval(
        prs, reviews_by_pr, target_sha, repository_owner, expected_pr_number, expected_base_sha
    )


def main() -> int:
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    target_sha = os.environ.get("TARGET_SHA", "")
    repository_owner = os.environ.get("REPOSITORY_OWNER", "")
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN", "")

    try:
        if repository.casefold() != TRUSTED_REPOSITORY.casefold():
            raise CheckValidationError("Refusing to verify a non-trusted repository.")
        if not SHA_RE.fullmatch(target_sha or ""):
            raise CheckValidationError("TARGET_SHA must be a full 40-character commit SHA.")
        pr_number = parse_pr_number(os.environ.get("PR_NUMBER", ""))
        protected_main_sha, fingerprints = fetch_workflow_content_fingerprints(pr_number, target_sha, token)
        validate_required_ruleset(fetch_required_ruleset())
        checks = fetch_check_runs(repository, target_sha, token)
        workflow_runs = fetch_workflow_runs(repository, target_sha)
        results = evaluate_required_checks(
            checks, workflow_runs, target_sha, pr_number, protected_main_sha, fingerprints
        )
        approved_pr_number, reviewer = fetch_independent_approval(
            target_sha, repository_owner, token, pr_number, protected_main_sha
        )
    except CheckValidationError as exc:
        print(f"Required CI/review verification DENIED: {exc}", file=sys.stderr)
        return 1

    lines = [
        f"CI and independent review verified for exact target SHA {target_sha.lower()} and PR #{pr_number}:",
        f"Protected main SHA: {protected_main_sha}",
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
        f"Independent approval: PR #{approved_pr_number}, reviewer @{reviewer}, exact target SHA {target_sha.lower()}.",
        f"Live Ruleset verified: ID {REQUIRED_RULESET_ID}, active on refs/heads/main, strict required checks, "
        "at least one approving review, and no bypass actors.",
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
