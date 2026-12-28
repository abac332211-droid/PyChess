#!/usr/bin/env python3
"""Fail-closed authorization gate for TT/SEE performance measurements."""
from __future__ import annotations

import os
import re
from typing import NamedTuple

AUTHORIZATION_PHRASE = "I_AUTHORIZE_TT_SEE_MEASUREMENTS_FOR_THIS_SHA"
_SHA_RE = re.compile(r"^[0-9a-fA-F]{40}$")


class Decision(NamedTuple):
    run: bool
    reason: str


def decide_execution(
    *,
    event_name: str,
    initial_actor: str,
    triggering_actor: str,
    repository_owner: str,
    authorization: str,
    expected_commit_sha: str,
    workflow_sha: str,
) -> Decision:
    """Allow only an owner-authorized manual run bound to the exact workflow SHA.

    Both the original actor and the actor initiating a re-run must be the
    repository owner. Pull-request and push events never authorize measures.
    """
    if event_name != "workflow_dispatch":
        return Decision(
            False,
            f"Automatic event '{event_name}' does not authorize TT/SEE measurements; use an owner-authorized workflow_dispatch.",
        )

    if not repository_owner:
        return Decision(False, "Repository owner identity is unavailable; measurements denied.")

    actors = (initial_actor, triggering_actor)
    if any(not actor or actor.casefold() != repository_owner.casefold() for actor in actors):
        return Decision(
            False,
            "Both the original actor and current triggering actor must be the repository owner; measurements denied.",
        )

    if authorization != AUTHORIZATION_PHRASE:
        return Decision(False, "The exact authorization phrase was not supplied; measurements denied.")

    if not _SHA_RE.fullmatch(expected_commit_sha or ""):
        return Decision(False, "A full 40-character expected commit SHA is required; measurements denied.")

    if not _SHA_RE.fullmatch(workflow_sha or ""):
        return Decision(False, "The workflow commit SHA is invalid or unavailable; measurements denied.")

    if expected_commit_sha.lower() != workflow_sha.lower():
        return Decision(False, "The authorized SHA does not match the workflow checkout SHA; measurements denied.")

    return Decision(True, f"Repository owner authorized TT/SEE measurements for exact SHA {workflow_sha}.")


def main() -> int:
    decision = decide_execution(
        event_name=os.environ.get("EVENT_NAME", ""),
        initial_actor=os.environ.get("INITIAL_ACTOR", ""),
        triggering_actor=os.environ.get("TRIGGERING_ACTOR", ""),
        repository_owner=os.environ.get("REPOSITORY_OWNER", ""),
        authorization=os.environ.get("AUTHORIZATION", ""),
        expected_commit_sha=os.environ.get("EXPECTED_COMMIT_SHA", ""),
        workflow_sha=os.environ.get("WORKFLOW_SHA", ""),
    )

    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as stream:
            stream.write(f"run={'true' if decision.run else 'false'}\n")
            stream.write(f"reason={decision.reason}\n")

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        initial_actor = os.environ.get("INITIAL_ACTOR", "")
        triggering_actor = os.environ.get("TRIGGERING_ACTOR", "")
        owner = os.environ.get("REPOSITORY_OWNER", "")
        expected_sha = os.environ.get("EXPECTED_COMMIT_SHA", "")
        workflow_sha = os.environ.get("WORKFLOW_SHA", "")
        safe_expected_sha = expected_sha if _SHA_RE.fullmatch(expected_sha) else "invalid or not supplied"
        safe_workflow_sha = workflow_sha if _SHA_RE.fullmatch(workflow_sha) else "invalid or unavailable"
        with open(summary_path, "a", encoding="utf-8") as stream:
            stream.write("### TT/SEE benchmark authorization\n")
            stream.write(f"- Event: {os.environ.get('EVENT_NAME', '')}\n")
            stream.write(f"- Original actor: {initial_actor or 'unavailable'}\n")
            stream.write(f"- Triggering actor: {triggering_actor or 'unavailable'}\n")
            stream.write(f"- Repository owner: {owner or 'unavailable'}\n")
            stream.write(f"- Expected SHA: {safe_expected_sha}\n")
            stream.write(f"- Workflow SHA: {safe_workflow_sha}\n")
            stream.write(f"- Decision: {'RUN' if decision.run else 'SKIP'}\n")
            stream.write(f"- Reason: {decision.reason}\n")

    print(f"TT/SEE benchmark decision: {'RUN' if decision.run else 'SKIP'} — {decision.reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
