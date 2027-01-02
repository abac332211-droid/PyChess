#!/usr/bin/env python3
"""Fail-closed runtime guard for trusted TT/SEE benchmark entry points."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

TRUSTED_REPOSITORY = "abac332211-droid/PyChess"
TRUSTED_OWNER = "abac332211-droid"
TRUSTED_WORKFLOW_PATH = ".github/workflows/tt-see-authorized-measurements.yml"
TRUSTED_WORKFLOW_REF = (
    f"{TRUSTED_REPOSITORY}/{TRUSTED_WORKFLOW_PATH}@refs/heads/main"
)
TRUSTED_JOB_ID = "owner-authorized-measurements"
TRUSTED_JOB_NAME = "Owner-authorized TT/SEE measurements (trusted main)"
TT_STEP_NAME = "Run owner-authorized TT-history measurement"
SEE_STEP_NAME = "Run owner-authorized SEE-ordering measurement"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
INT_RE = re.compile(r"^[1-9][0-9]*$")


class BenchmarkExecutionDenied(RuntimeError):
    """Raised before engine search unless a live trusted run is verified."""


def _deny(reason: str) -> None:
    raise BenchmarkExecutionDenied(reason)


def _github_get(url: str, token: str, *, timeout: int = 15) -> Any:
    request = Request(url, headers={
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "PyChess-trusted-benchmark-runtime-guard",
    })
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, ValueError) as exc:
        _deny(f"GitHub provenance API read failed: {exc}")


def _git_sha(root: Path, revision: str, runner: Callable[..., Any]) -> str:
    try:
        result = runner(
            ["git", "rev-parse", revision], cwd=str(root), check=True,
            capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        _deny(f"Unable to verify Git checkout: {exc}")
    value = str(getattr(result, "stdout", "") or "").strip().lower()
    if not SHA_RE.fullmatch(value):
        _deny(f"Git returned an invalid SHA for {revision}.")
    return value


def _require_success_step(job: dict[str, Any], name: str) -> None:
    matches = [
        item for item in job.get("steps", [])
        if isinstance(item, dict) and item.get("name") == name
    ]
    if len(matches) != 1 or matches[0].get("status") != "completed" or matches[0].get("conclusion") != "success":
        _deny(f"Required trusted controller step is missing, duplicated, or unsuccessful: {name}.")


def require_authorized_measurement(
    measurement: str,
    *,
    environ: dict[str, str] | None = None,
    api_get: Callable[[str, str], Any] = _github_get,
    git_runner: Callable[..., Any] = subprocess.run,
    policy_root: Path | None = None,
) -> None:
    """Allow only the active TT/SEE step in the exact trusted owner-dispatch run."""
    env = os.environ if environ is None else environ
    if measurement not in {"tt", "see"}:
        _deny("Unknown measurement entry point.")
    expected_step = TT_STEP_NAME if measurement == "tt" else SEE_STEP_NAME
    exact_context = {
        "GITHUB_ACTIONS": "true",
        "GITHUB_REPOSITORY": TRUSTED_REPOSITORY,
        "GITHUB_EVENT_NAME": "repository_dispatch",
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_WORKFLOW_REF": TRUSTED_WORKFLOW_REF,
        "GITHUB_JOB": TRUSTED_JOB_ID,
        "GITHUB_REF_PROTECTED": "true",
        "PYCHESS_TT_SEE_AUTHORIZATION_VERIFIED": "true",
    }
    for key, expected in exact_context.items():
        if env.get(key, "").casefold() != expected.casefold():
            _deny(f"Trusted GitHub Actions context missing or mismatched: {key}.")

    workflow_sha = env.get("GITHUB_WORKFLOW_SHA", "").lower()
    event_sha = env.get("GITHUB_SHA", "").lower()
    target_sha = env.get("PYCHESS_TARGET_SHA", "").lower()
    if (
        not SHA_RE.fullmatch(workflow_sha)
        or env.get("PYCHESS_TRUSTED_WORKFLOW_SHA", "").lower() != workflow_sha
        or not SHA_RE.fullmatch(event_sha)
        or not SHA_RE.fullmatch(target_sha)
        or target_sha == workflow_sha
        or env.get("PYCHESS_CHECKED_OUT_SHA", "").lower() != target_sha
        or not SHA_RE.fullmatch(env.get("PYCHESS_TARGET_TREE_SHA", "").lower())
    ):
        _deny("Trusted workflow, event, or exact target SHA/tree evidence is missing or inconsistent.")

    run_id_raw, attempt_raw = env.get("GITHUB_RUN_ID", ""), env.get("GITHUB_RUN_ATTEMPT", "")
    if not INT_RE.fullmatch(run_id_raw) or not INT_RE.fullmatch(attempt_raw):
        _deny("GitHub run ID or run attempt is missing or malformed.")
    run_id, attempt = int(run_id_raw), int(attempt_raw)
    if attempt != 1:
        _deny("Workflow re-runs are denied; a fresh owner dispatch is required.")
    token = env.get("GITHUB_TOKEN", "")
    if not token:
        _deny("A live GitHub Actions token is required to validate the executing run.")

    target_root_raw = env.get("PYCHESS_TARGET_ROOT", "")
    if not target_root_raw or not Path(target_root_raw).is_dir():
        _deny("Exact target checkout directory is missing.")
    target_root = Path(target_root_raw).resolve()
    trusted_root = (policy_root or Path(__file__).resolve().parents[1]).resolve()
    if _git_sha(trusted_root, "HEAD", git_runner) != workflow_sha:
        _deny("Trusted benchmark runner is not checked out at github.workflow_sha.")
    if _git_sha(target_root, "HEAD", git_runner) != target_sha:
        _deny("Target checkout HEAD does not match the authorized target SHA.")
    if _git_sha(target_root, "HEAD^{tree}", git_runner) != env["PYCHESS_TARGET_TREE_SHA"].lower():
        _deny("Target checkout tree does not match the authorized target tree SHA.")

    api_root = f"https://api.github.com/repos/{TRUSTED_REPOSITORY}"
    run = api_get(f"{api_root}/actions/runs/{run_id}", token)
    repo = run.get("repository") if isinstance(run, dict) else None
    actor = run.get("actor") if isinstance(run, dict) else None
    triggering = run.get("triggering_actor") if isinstance(run, dict) else None
    workflow_id = run.get("workflow_id") if isinstance(run, dict) else None
    if (
        not isinstance(run, dict)
        or run.get("id") != run_id
        or run.get("run_attempt") != attempt
        or run.get("event") != "repository_dispatch"
        or run.get("head_branch") != "main"
        or str(run.get("head_sha") or "").lower() != event_sha
        or run.get("status") != "in_progress"
        or run.get("conclusion") is not None
        or not isinstance(repo, dict)
        or repo.get("id") != 1488040509
        or str(repo.get("full_name") or "").casefold() != TRUSTED_REPOSITORY.casefold()
        or not isinstance(actor, dict)
        or str(actor.get("login") or "").casefold() != TRUSTED_OWNER.casefold()
        or not isinstance(triggering, dict)
        or str(triggering.get("login") or "").casefold() != TRUSTED_OWNER.casefold()
        or not isinstance(workflow_id, int)
        or isinstance(workflow_id, bool)
        or workflow_id < 1
    ):
        _deny("GitHub API did not prove the exact live owner-dispatched workflow run.")

    workflow = api_get(f"{api_root}/actions/workflows/{workflow_id}", token)
    if not isinstance(workflow, dict) or workflow.get("path") != TRUSTED_WORKFLOW_PATH or workflow.get("state") != "active":
        _deny("Executing run is not bound to the active trusted TT/SEE workflow.")

    jobs_payload = api_get(
        f"{api_root}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100&page=1",
        token,
    )
    if (
        not isinstance(jobs_payload, dict)
        or not isinstance(jobs_payload.get("jobs"), list)
        or jobs_payload.get("total_count") != len(jobs_payload["jobs"])
        or len(jobs_payload["jobs"]) != 1
    ):
        _deny("GitHub Actions job evidence is incomplete, paginated, or ambiguous.")
    job = jobs_payload["jobs"][0]
    if (
        not isinstance(job, dict)
        or job.get("name") != TRUSTED_JOB_NAME
        or job.get("status") != "in_progress"
        or job.get("conclusion") is not None
        or not isinstance(job.get("steps"), list)
    ):
        _deny("No unique active trusted TT/SEE measurement job exists in this run attempt.")

    for name in (
        "Confirm trusted policy checkout",
        "Evaluate trusted owner authorization before target checkout",
        "Verify all four required CI checks on the exact target SHA",
        "Checkout the exact authorized target commit",
        "Verify target checkout and record benchmark-source hashes",
    ):
        _require_success_step(job, name)

    current = [
        item for item in job["steps"]
        if isinstance(item, dict) and item.get("name") == expected_step
    ]
    if len(current) != 1 or current[0].get("status") != "in_progress" or current[0].get("conclusion") is not None:
        _deny(f"Current job is not executing the authorized {measurement.upper()} step.")
    if measurement == "see":
        _require_success_step(job, TT_STEP_NAME)

    # Do not expose the read-only token to target engine modules or their subprocesses.
    if env is os.environ:
        os.environ.pop("GITHUB_TOKEN", None)
