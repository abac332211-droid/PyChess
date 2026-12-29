#!/usr/bin/env python3
"""Fail-closed gate loaded from the protected default-branch workflow source.

This helper is intentionally executed from the trusted main-branch revision
before any target-SHA source is checked out. The target commit is an input,
not the source of the authorization policy.
"""
from __future__ import annotations

import os
import re
from typing import NamedTuple

AUTHORIZATION_PHRASE = "I_AUTHORIZE_TT_SEE_MEASUREMENTS_FOR_THIS_SHA"
TRUSTED_REPOSITORY = "abac332211-droid/PyChess"
TRUSTED_OWNER = "abac332211-droid"
TRUSTED_BRANCH = "main"
TRUSTED_WORKFLOW_PATH = ".github/workflows/tt-see-authorized-measurements.yml"
SHA_RE = re.compile(r"^[0-9a-fA-F]{40}$")


class Decision(NamedTuple):
    run: bool
    reason: str


def decide_execution(
    *,
    event_name: str,
    initial_actor: str,
    triggering_actor: str,
    repository_owner: str,
    repository: str,
    run_ref: str,
    workflow_ref: str,
    workflow_sha: str,
    ref_protected: str,
    authorization: str,
    expected_target_sha: str,
) -> Decision:
    """Allow only an owner dispatch from trusted main for a separate target SHA.

    repository_dispatch is used because GitHub runs that event from the
    default branch. workflow_dispatch can target another branch, which would
    let that branch supply its own modified authorization workflow.
    """
    if event_name != "repository_dispatch":
        return Decision(False, "Only repository_dispatch from the default branch is permitted.")

    if repository.casefold() != TRUSTED_REPOSITORY.casefold():
        return Decision(False, "Repository identity is not the trusted PyChess repository.")

    if repository_owner.casefold() != TRUSTED_OWNER.casefold():
        return Decision(False, "Repository owner identity is not the expected owner.")

    expected_ref = f"refs/heads/{TRUSTED_BRANCH}"
    if run_ref != expected_ref:
        return Decision(False, "Dispatch did not run from the protected default branch.")

    expected_workflow_ref = (
        f"{TRUSTED_REPOSITORY}/{TRUSTED_WORKFLOW_PATH}@{expected_ref}"
    )
    if workflow_ref != expected_workflow_ref:
        return Decision(False, "Workflow source is not the trusted default-branch workflow.")

    if ref_protected.casefold() != "true":
        return Decision(False, "Default branch protection is not reported active; measurements denied.")

    if not SHA_RE.fullmatch(workflow_sha or ""):
        return Decision(False, "Trusted workflow source SHA is missing or malformed.")

    actors = (initial_actor, triggering_actor)
    if any(not actor or actor.casefold() != repository_owner.casefold() for actor in actors):
        return Decision(
            False,
            "Both the original actor and current triggering actor must be the repository owner.",
        )

    if authorization != AUTHORIZATION_PHRASE:
        return Decision(False, "The exact owner authorization phrase was not supplied.")

    if not SHA_RE.fullmatch(expected_target_sha or ""):
        return Decision(False, "A full 40-character target commit SHA is required.")

    return Decision(
        True,
        "Owner authorized TT/SEE measurements for target SHA "
        f"{expected_target_sha.lower()} using trusted workflow source "
        f"{workflow_sha.lower()} on protected main.",
    )


def main() -> int:
    decision = decide_execution(
        event_name=os.environ.get("EVENT_NAME", ""),
        initial_actor=os.environ.get("INITIAL_ACTOR", ""),
        triggering_actor=os.environ.get("TRIGGERING_ACTOR", ""),
        repository_owner=os.environ.get("REPOSITORY_OWNER", ""),
        repository=os.environ.get("REPOSITORY", ""),
        run_ref=os.environ.get("RUN_REF", ""),
        workflow_ref=os.environ.get("WORKFLOW_REF", ""),
        workflow_sha=os.environ.get("WORKFLOW_SHA", ""),
        ref_protected=os.environ.get("REF_PROTECTED", ""),
        authorization=os.environ.get("AUTHORIZATION", ""),
        expected_target_sha=os.environ.get("EXPECTED_TARGET_SHA", ""),
    )

    target_sha = os.environ.get("EXPECTED_TARGET_SHA", "")
    workflow_sha = os.environ.get("WORKFLOW_SHA", "")
    safe_target_sha = target_sha.lower() if SHA_RE.fullmatch(target_sha) else "invalid or not supplied"
    safe_workflow_sha = workflow_sha.lower() if SHA_RE.fullmatch(workflow_sha) else "invalid or unavailable"

    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as stream:
            stream.write(f"run={'true' if decision.run else 'false'}\n")
            stream.write(f"reason={decision.reason}\n")

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as stream:
            stream.write("### Trusted TT/SEE authorization gate\n")
            stream.write(f"- Event: {os.environ.get('EVENT_NAME', 'unavailable')}\n")
            stream.write(f"- Repository: {os.environ.get('REPOSITORY', 'unavailable')}\n")
            stream.write(f"- Ref: {os.environ.get('RUN_REF', 'unavailable')}\n")
            stream.write(f"- Workflow source: {os.environ.get('WORKFLOW_REF', 'unavailable')}\n")
            stream.write(f"- Workflow source SHA: {safe_workflow_sha}\n")
            stream.write(f"- Target SHA: {safe_target_sha}\n")
            stream.write(f"- Ref protected: {os.environ.get('REF_PROTECTED', 'unavailable')}\n")
            stream.write(f"- Original actor: {os.environ.get('INITIAL_ACTOR', 'unavailable')}\n")
            stream.write(f"- Triggering actor: {os.environ.get('TRIGGERING_ACTOR', 'unavailable')}\n")
            stream.write(f"- Decision: {'AUTHORIZE' if decision.run else 'DENY'}\n")
            stream.write(f"- Reason: {decision.reason}\n")

    print(f"TT/SEE authorization: {'AUTHORIZE' if decision.run else 'DENY'} — {decision.reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
