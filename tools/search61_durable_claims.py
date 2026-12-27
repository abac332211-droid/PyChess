"""Fail-closed client for an external, durable SEARCH-61 operation-claim service.

This client deliberately does not fall back to runner-local files. A deployment must
provide a transactional service implementing the documented /v1/claims contract.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from typing import Any, Callable, Mapping, Sequence


class DurableClaimError(RuntimeError):
    """A durable operation claim could not be acquired or verified."""


def canonical_json(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")


def operation_key(
    repository: str,
    experiment_id: str,
    operation_id: str,
    batch_id: str,
) -> str:
    fields = (repository, experiment_id, operation_id, batch_id)
    if any(not isinstance(value, str) or not value.strip() for value in fields):
        raise DurableClaimError("Repository, experiment, operation and batch IDs are all required")
    if len(operation_id) > 512 or len(batch_id) > 256 or len(experiment_id) > 128:
        raise DurableClaimError("Durable claim identity exceeds its bounded field size")
    return hashlib.sha256(canonical_json({
        "repository": repository.casefold(),
        "experiment_id": experiment_id,
        "operation_id": operation_id,
        "batch_id": batch_id,
    })).hexdigest()


def command_sha256(command: Sequence[str]) -> str:
    if not isinstance(command, (list, tuple)) or not command or any(
        not isinstance(item, str) for item in command
    ):
        raise DurableClaimError("Claim command must be a non-empty string argv sequence")
    return hashlib.sha256(canonical_json(list(command))).hexdigest()


def reserve_durable_claim(
    *,
    experiment_id: str,
    operation_id: str,
    batch_id: str,
    command: Sequence[str],
    run_key: str,
    run_attempt: str,
    resume_of_operation_key: str | None = None,
    checkpoint_sha256: str | None = None,
    config_sha256: str | None = None,
    environ: Mapping[str, str] | None = None,
    opener: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Atomically reserve one operation or an explicitly checkpointed resume.

    The remote service, not this client, owns atomicity, persistence, fencing and
    duplicate detection. Missing service configuration always denies execution.
    """
    env = os.environ if environ is None else environ
    endpoint = env.get("SEARCH61_CLAIM_API_URL", "").strip()
    token = env.get("SEARCH61_CLAIM_API_TOKEN", "").strip()
    repository = env.get("GITHUB_REPOSITORY", "").strip()
    run_id = env.get("GITHUB_RUN_ID", "").strip()

    if not endpoint or not token:
        raise DurableClaimError(
            "Durable claim service is not configured; SEARCH-61 Fastchess launch is denied"
        )
    if not repository or not run_id:
        raise DurableClaimError(
            "Durable claims require GITHUB_REPOSITORY and GITHUB_RUN_ID"
        )
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise DurableClaimError("GITHUB_REPOSITORY is malformed")
    if not run_id.isdecimal() or not run_attempt.isdecimal() or int(run_attempt) != 1:
        raise DurableClaimError("Durable claim requires a first-attempt numeric GitHub Run identity")
    if run_key != f"github:{repository}:{run_id}":
        raise DurableClaimError("Run key does not match the current GitHub repository and Run ID")
    head_sha = env.get("GITHUB_SHA", "")
    if not re.fullmatch(r"[0-9a-f]{40}", head_sha):
        raise DurableClaimError("GITHUB_SHA must be the exact 40-character lowercase commit SHA")
    parsed_endpoint = urlsplit(endpoint)
    if (
        parsed_endpoint.scheme != "https" or not parsed_endpoint.hostname
        or parsed_endpoint.username is not None or parsed_endpoint.password is not None
        or parsed_endpoint.query or parsed_endpoint.fragment
    ):
        raise DurableClaimError("Durable claim endpoint must be a plain HTTPS endpoint without userinfo, query or fragment")
    if config_sha256 is not None and not re.fullmatch(r"[0-9a-f]{64}", config_sha256):
        raise DurableClaimError("config_sha256 must be a lowercase SHA-256 digest")
    if resume_of_operation_key is None and checkpoint_sha256 is not None:
        raise DurableClaimError("Resume checkpoint hash was supplied without a prior operation key")
    if resume_of_operation_key is not None:
        if not re.fullmatch(r"[0-9a-f]{64}", resume_of_operation_key):
            raise DurableClaimError("resume_of_operation_key must be a lowercase SHA-256")
        if not isinstance(checkpoint_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", checkpoint_sha256):
            raise DurableClaimError("A verified SHA-256 checkpoint is required for a resumed operation")

    key = operation_key(repository, experiment_id, operation_id, batch_id)
    digest = command_sha256(command)
    payload = {
        "schema": "search61-durable-claim/v1",
        "repository": repository,
        "experiment_id": experiment_id,
        "operation_id": operation_id,
        "batch_id": batch_id,
        "operation_key": key,
        "run": {
            "id": run_id,
            "key": run_key,
            "attempt": int(run_attempt),
            "workflow": env.get("GITHUB_WORKFLOW"),
            "head_sha": head_sha,
        },
        "command_sha256": digest,
        "config_sha256": config_sha256,
        "resume": None if resume_of_operation_key is None else {
            "resume_of_operation_key": resume_of_operation_key,
            "checkpoint_sha256": checkpoint_sha256,
        },
    }
    resume = payload["resume"] is not None
    url = endpoint.rstrip("/") + ("/v1/claims/resume" if resume else "/v1/claims")
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Idempotency-Key": key,
    }
    request = urllib.request.Request(
        url, data=canonical_json(payload), headers=headers, method="POST"
    )
    def _open_without_redirects(req, timeout):
        class _DenyRedirects(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, _req, _fp, _code, _msg, _headers, _newurl):
                return None
        return urllib.request.build_opener(_DenyRedirects()).open(req, timeout=timeout)

    send = opener or _open_without_redirects
    try:
        with send(request, timeout=10) as response:
            status_code = getattr(response, "status", getattr(response, "code", 200))
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 409:
            raise DurableClaimError(
                f"Durable operation claim already exists; duplicate launch denied: {key}"
            ) from exc
        raise DurableClaimError(f"Durable claim service rejected the request with HTTP {exc.code}") from exc
    except (OSError, urllib.error.URLError, TimeoutError, UnicodeError, json.JSONDecodeError) as exc:
        raise DurableClaimError(f"Durable claim service unavailable or returned invalid data: {exc}") from exc

    expected_status = "RESUMED" if resume else "CLAIMED"
    if status_code != 201 or not isinstance(body, dict):
        raise DurableClaimError(f"Durable claim service returned an unexpected HTTP status: {status_code}")
    if (
        body.get("status") != expected_status
        or body.get("durability") != "persistent-atomic"
        or body.get("operation_key") != key
        or body.get("experiment_id") != experiment_id
        or body.get("batch_id") != batch_id
        or str(body.get("run_id")) != run_id
        or body.get("head_sha") != head_sha
        or body.get("command_sha256") != digest
        or body.get("config_sha256") != config_sha256
        or not isinstance(body.get("claim_id"), str)
        or not body["claim_id"].strip()
        or isinstance(body.get("lease_epoch"), bool)
        or not isinstance(body.get("lease_epoch"), int)
        or body["lease_epoch"] < 1
    ):
        raise DurableClaimError("Durable claim response does not bind the accepted claim to this exact operation")
    if resume and (
        body.get("resume_of_operation_key") != resume_of_operation_key
        or body.get("checkpoint_sha256") != checkpoint_sha256
    ):
        raise DurableClaimError("Durable resume response does not bind the prior claim and checkpoint")
    return body
