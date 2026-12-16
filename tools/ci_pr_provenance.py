#!/usr/bin/env python3
"""Record and validate the exact source revision exercised by pull-request CI."""

from __future__ import annotations

import json
import os
import subprocess
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def _git_parents(sha: str) -> list[str]:
    # rev-list suppresses parent traversal at a shallow-clone boundary.
    # The raw commit object still carries its parent headers, so read those
    # directly and keep verification independent of checkout fetch-depth.
    raw = subprocess.check_output(
        ["git", "cat-file", "-p", sha],
        text=True,
    )
    parents = [
        line.removeprefix("parent ").strip()
        for line in raw.splitlines()
        if line.startswith("parent ")
    ]
    return parents


def _git_is_ancestor(
    ancestor: str, descendant: str, cwd: str | os.PathLike[str] | None = None
) -> bool:
    result = subprocess.run(
        ["git", "merge-base", "--is-ancestor", ancestor, descendant],
        cwd=cwd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    if result.returncode == 0:
        return True
    if result.returncode == 1:
        return False
    raise RuntimeError(
        "Could not verify pull-request base ancestry: "
        f"git merge-base exited {result.returncode}: {result.stderr.strip()}"
    )


def derive_provenance(
    event: dict[str, Any],
    checked_out_sha: str,
    parents: list[str],
    api_pr: dict[str, Any] | None = None,
    base_is_ancestor: bool = False,
) -> dict[str, str]:
    """Derive metadata without trusting a possibly stale event merge_commit_sha."""
    pr = event.get("pull_request") or {}
    source = "not_available"
    head = ""
    base = ""
    event_merge = ""
    number = ""

    if pr:
        head = str((pr.get("head") or {}).get("sha") or "")
        base = str((pr.get("base") or {}).get("sha") or "")
        event_merge = str(pr.get("merge_commit_sha") or "")
        number = str(pr.get("number") or "")
        source = "pull_request_event"
    elif api_pr:
        head = str((api_pr.get("head") or {}).get("sha") or "")
        base = str((api_pr.get("base") or {}).get("sha") or "")
        event_merge = str(api_pr.get("merge_commit_sha") or "")
        number = str(api_pr.get("number") or "")
        source = "github_api_current_open_pr_head_only"

    if pr:
        if not base or not head or len(parents) != 2 or parents[1] != head:
            raise RuntimeError(
                "Pull-request checkout is not the expected synthetic merge commit: "
                f"expected exactly two parents with head {head!r} second, got {parents!r}; "
                f"checked_out_sha={checked_out_sha}"
            )
        parent_base, parent_head = parents
        if parent_base != base and not base_is_ancestor:
            raise RuntimeError(
                "Pull-request merge base is not the event base or a verified descendant: "
                f"event_base={base!r}, merge_parent_base={parent_base!r}; "
                f"checked_out_sha={checked_out_sha}"
            )
        merge_sha = checked_out_sha
        verified = "true"
        source = (
            "pull_request_event_parent_verified"
            if parent_base == base
            else "pull_request_event_base_ancestor_verified"
        )
        ref_kind = "pull_request_merge"
    else:
        # A push/workflow_dispatch checkout is not a PR merge commit merely
        # because an open PR happens to point at the same branch.
        merge_sha = ""
        verified = "false"
        parent_base = ""
        parent_head = ""
        ref_kind = "branch_checkout"

    return {
        "pr_head_sha": head,
        "pr_base_sha": base,
        "pr_event_merge_sha": event_merge,
        "pr_merge_sha": merge_sha,
        "pr_merge_parent_base_sha": parent_base,
        "pr_merge_parent_head_sha": parent_head,
        "pr_merge_verified": verified,
        "tested_ref_kind": ref_kind,
        "pr_number": number,
        "pr_metadata_source": source,
        "checked_out_sha": checked_out_sha,
    }


def _find_open_pr(repository: str, branch: str, token: str) -> dict[str, Any] | None:
    if not repository or not branch or not token:
        return None
    owner = repository.split("/", 1)[0]
    query = urlencode({
        "state": "open",
        "head": f"{owner}:{branch}",
        "per_page": "100",
    })
    request = Request(
        f"https://api.github.com/repos/{repository}/pulls?{query}",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urlopen(request, timeout=10) as response:
        candidates = json.load(response)
    candidates = [
        item for item in candidates
        if (item.get("head") or {}).get("ref") == branch
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda item: item.get("updated_at", ""))


def main() -> None:
    event_path = os.environ["GITHUB_EVENT_PATH"]
    with open(event_path, encoding="utf-8") as stream:
        event = json.load(stream)

    checked_out = subprocess.check_output(
        ["git", "rev-parse", "HEAD"],
        text=True,
    ).strip()
    parents = _git_parents(checked_out)
    pr_event = event.get("pull_request") or {}
    event_base = str((pr_event.get("base") or {}).get("sha") or "")
    base_is_ancestor = bool(
        pr_event
        and event_base
        and len(parents) == 2
        and parents[0] != event_base
        and _git_is_ancestor(event_base, parents[0])
    )

    api_pr = None
    if not event.get("pull_request"):
        try:
            api_pr = _find_open_pr(
                os.environ.get("GITHUB_REPOSITORY", ""),
                os.environ.get("GITHUB_REF_NAME", ""),
                os.environ.get("GH_TOKEN", ""),
            )
        except Exception as exc:
            # A metadata lookup failure must never invent a merge SHA. The
            # checked-out commit remains recorded and the source is explicit.
            api_pr = None
            lookup_error = type(exc).__name__
        else:
            lookup_error = ""
    else:
        lookup_error = ""

    metadata = derive_provenance(
        event, checked_out, parents, api_pr, base_is_ancestor=base_is_ancestor
    )
    if lookup_error:
        metadata["pr_metadata_source"] = f"github_api_lookup_failed_{lookup_error}"

    output_lines = [f"{key}={value}" for key, value in metadata.items()]
    output_path = os.environ.get("GITHUB_OUTPUT")
    destination = open(output_path, "a", encoding="utf-8") if output_path else None
    try:
        stream = destination or __import__("sys").stdout
        stream.write("\n".join(output_lines) + "\n")
    finally:
        if destination:
            destination.close()


if __name__ == "__main__":
    main()
