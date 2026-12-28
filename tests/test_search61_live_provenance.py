from __future__ import annotations

import os
import unittest

from tools.verify_search61_state12 import verify_remote_provenance


REPOSITORY = "abac332211-droid/PyChess"
HARNESS_SHA = "223955aca1c56b49c4889f5be19476fd2a12f7bb"
RUN_ID = "52155510532"

# These IDs and metadata were captured from GitHub's read-only Actions API.
# This test deliberately validates API ownership only; the checkpoint payload's
# embedded identity is checked separately and is not promoted to State-12 evidence.
PROVENANCE = {
    "repository": REPOSITORY,
    "run_ids": [RUN_ID],
    "artifact_ids": ["17994846022", "17993089867"],
    "artifact_run_map": {
        "17994846022": RUN_ID,
        "17993089867": RUN_ID,
    },
    "artifact_digests": {
        "17994846022": "f7fc935843bcd16d15f72c15d05c2538e07646a8e079beb67efe5392a0ac22d5",
        "17993089867": "65eec318d60e14cd3b789152687c94ee0ec48a897a25b8601793f861b55ee3fa",
    },
    "artifact_names": {
        "17994846022": "search61-resume-checkpoint-52155510532",
        "17993089867": "search61-resume-restored-52155510532",
    },
    "artifact_sizes": {
        "17994846022": 27614,
        "17993089867": 27673,
    },
    "run_metadata": {
        RUN_ID: {
            "head_sha": HARNESS_SHA,
            "head_branch": "benchmark/search-61-equal-resource-strength-2026-12-25",
            "event": "pull_request",
            "created_at": "2026-12-27T18:53:19Z",
            "run_attempt": 1,
            "workflow_id": 468838041,
            "workflow_path": ".github/workflows/search-61-resume-validation.yml",
        },
    },
    "commit_shas": {
        "baseline_sha": "4d6c19a78d00b71edcbed1f3898df10c04a67631",
        "candidate_sha": "95bb9f9b410936c8c9e6b946f543bb3a00e92faf",
        "harness_sha": HARNESS_SHA,
    },
}


class LiveGitHubProvenanceTests(unittest.TestCase):
    def test_run_and_both_artifacts_match_live_github_api(self):
        if not (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")):
            self.skipTest("Read-only GitHub Actions token is unavailable")
        result = verify_remote_provenance(
            PROVENANCE,
            expected_harness_sha=HARNESS_SHA,
        )
        self.assertEqual(result["status"], "PASS", result["detail"])


if __name__ == "__main__":
    unittest.main()
