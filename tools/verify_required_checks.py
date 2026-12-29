#!/usr/bin/env python3
"""Verify the four active main-branch Ruleset checks on one exact target SHA."""
from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from tools.benchmark_execution_authorization import TRUSTED_REPOSITORY, SHA_RE


REQUIRED_CHECKS = (
    "Validate Python 3.11",
    "Validate Python 3.12",
    "Browser integration and evidence (Python 3.12)",
    "Build PyChess APK and test on Android emulator",
)


@dataclass(frozen=True)
class CheckResult:
    name: str
    check_run_id: int | None
    status: str
    conclusion: str


class CheckValidationError(RuntimeError):
    pass


def _latest_check(checks: list[dict[str, Any]]) -> dict[str, Any]:
    """Choose the newest attempt so an older success cannot hide a newer failure."""
    return max(
        checks,
        key=lambda check: (
            str(check.get("started_at") or check.get("created_at") or ""),
            int(check.get("id") or 0),
        ),
    )


def evaluate_required_checks(
    check_runs: list[dict[str, Any]], target_sha: str
) -> list[CheckResult]:
    """Require the latest run of each required context to succeed on target_sha."""
    if not SHA_RE.fullmatch(target_sha or ""):
        raise CheckValidationError("Target SHA must be a full 40-character commit SHA.")

    results: list[CheckResult] = []
    failures: list[str] = []

    for name in REQUIRED_CHECKS:
        exact = [
            check
            for check in check_runs
            if check.get("name") == name and
            str(check.get("head_sha") or "").lower() == target_sha.lower()
        ]
        if not exact:
            result = CheckResult(name, None, "missing", "missing")
            results.append(result)
            failures.append(f"{name}: no check run bound to {target_sha}")
            continue

        latest = _latest_check(exact)
        status = str(latest.get("status") or "unknown").lower()
        conclusion = str(latest.get("conclusion") or "none").lower()
        run_id = latest.get("id")
        result = CheckResult(name, int(run_id) if run_id is not None else None, status, conclusion)
        results.append(result)

        if status != "completed" or conclusion != "success":
            failures.append(
                f"{name}: latest run id={run_id} is {status}/{conclusion}, not completed/success"
            )

    if failures:
        raise CheckValidationError("; ".join(failures))
    return results


def fetch_check_runs(
    repository: str,
    target_sha: str,
    token: str,
    *,
    timeout: int = 20,
) -> list[dict[str, Any]]:
    """Fetch every check-run page for target_sha using the GitHub REST API."""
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
        request = Request(
            url,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token}",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "PyChess-trusted-TT-SEE-check-verifier",
            },
        )
        try:
            with urlopen(request, timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, TimeoutError, ValueError) as exc:
            raise CheckValidationError(f"Could not fetch GitHub check runs: {exc}") from exc

        page_runs = payload.get("check_runs")
        if not isinstance(page_runs, list):
            raise CheckValidationError("GitHub check-runs response has no check_runs array.")
        results.extend(page_runs)
        total_count = payload.get("total_count")
        if not isinstance(total_count, int):
            raise CheckValidationError("GitHub check-runs response has no valid total_count.")
        if len(results) >= total_count or not page_runs:
            return results
        page += 1

    raise CheckValidationError("GitHub check-runs pagination exceeded 50 pages; refusing to proceed.")


def main() -> int:
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    target_sha = os.environ.get("TARGET_SHA", "")
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN", "")

    try:
        runs = fetch_check_runs(repository, target_sha, token)
        results = evaluate_required_checks(runs, target_sha)
    except CheckValidationError as exc:
        print(f"Required CI verification DENIED: {exc}", file=sys.stderr)
        return 1

    lines = [
        f"Required CI checks verified for exact target SHA {target_sha.lower()}:",
        "| Required check | Check Run ID | Status | Conclusion |",
        "|---|---:|---|---|",
    ]
    for result in results:
        lines.append(
            f"| {result.name} | {result.check_run_id} | {result.status} | {result.conclusion} |"
        )

    report = "\n".join(lines) + "\n"
    print(report, end="")
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as stream:
            stream.write(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
