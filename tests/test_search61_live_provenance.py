from __future__ import annotations

import copy
import json
import os
import unittest
import urllib.request
from pathlib import Path

from tools.verify_search61_state12 import verify_remote_provenance

API = "https://api.github.com"
WORKFLOW_PATH = ".github/workflows/search-61-resume-validation.yml"
CHECKPOINT_PREFIX = "search61-resume-checkpoint-"
RESTORED_PREFIX = "search61-resume-restored-"


def _digest(value: str) -> str:
    return str(value).strip().removeprefix("sha256:")


def _github_json(url: str, token: str) -> dict:
    request = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "PyChess-SEARCH61-dynamic-provenance-test",
    })
    with urllib.request.urlopen(request, timeout=20) as response:
        value = json.loads(response.read().decode("utf-8"))
    if not isinstance(value, dict):
        raise AssertionError(f"GitHub API returned a non-object response for {url}")
    return value


def _load_state(directory: str) -> dict:
    path = Path(directory) / "state.json"
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or not isinstance(value.get("identity"), dict):
        raise AssertionError(f"Checkpoint state is missing or malformed: {path}")
    return value


def _assert_synthetic_checkpoint(directory: str, harness_sha: str) -> dict:
    state = _load_state(directory)
    if state.get("completed_pairs") != 0 or state.get("target_pairs") != 640:
        raise AssertionError(
            f"Synthetic checkpoint must remain at 0/640; "
            f"found {state.get('completed_pairs')!r}/{state.get('target_pairs')!r}"
        )
    identity = state["identity"]
    if identity.get("harness_sha") != harness_sha:
        raise AssertionError(
            f"Checkpoint Harness SHA differs from this Run: "
            f"{identity.get('harness_sha')!r} != {harness_sha!r}"
        )
    if not all(identity.get(key) for key in ("baseline_sha", "candidate_sha", "harness_sha")):
        raise AssertionError("Checkpoint identity is missing Baseline/Candidate/Harness pins")
    records = [
        line for line in (Path(directory) / "events.chain.ndjson").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if not records:
        raise AssertionError("Synthetic checkpoint journal is empty")
    first = json.loads(records[0])
    event = first.get("event") if isinstance(first, dict) else None
    if not isinstance(event, dict) or event.get("source_classification") != "synthetic":
        raise AssertionError("Checkpoint journal is not explicitly classified as synthetic")
    if event.get("completed_pairs") != 0 or event.get("target_pairs") != 640:
        raise AssertionError("Synthetic checkpoint journal does not preserve the 0/640 count")
    return state


class LiveGitHubProvenanceTests(unittest.TestCase):
    """Current-run proof; no historical Run or Artifact IDs are retained."""

    @classmethod
    def setUpClass(cls):
        required = {
            "GITHUB_TOKEN", "GITHUB_REPOSITORY", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT",
            "HARNESS_SHA", "CHECKPOINT_ARTIFACT_ID", "RESTORED_ARTIFACT_ID",
            "CHECKPOINT_ARTIFACT_DIGEST", "RESTORED_ARTIFACT_DIGEST",
            "CHECKPOINT_DIRECTORY", "RESTORED_DIRECTORY",
        }
        if os.environ.get("PROVENANCE_LIVE_REQUIRED") != "true":
            raise unittest.SkipTest(
                "Live GitHub provenance is isolated to the provenance-live workflow job"
            )
        missing = sorted(key for key in required if not os.environ.get(key))
        if missing:
            raise AssertionError(
                "Dedicated live provenance job is missing required inputs: " + ", ".join(missing)
            )
        cls.token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        cls.repository = os.environ["GITHUB_REPOSITORY"]
        cls.run_id = os.environ["GITHUB_RUN_ID"]
        cls.run_attempt = int(os.environ["GITHUB_RUN_ATTEMPT"])
        cls.harness_sha = os.environ["HARNESS_SHA"]
        cls.checkpoint_id = os.environ["CHECKPOINT_ARTIFACT_ID"]
        cls.restored_id = os.environ["RESTORED_ARTIFACT_ID"]
        cls.checkpoint_digest = _digest(os.environ["CHECKPOINT_ARTIFACT_DIGEST"])
        cls.restored_digest = _digest(os.environ["RESTORED_ARTIFACT_DIGEST"])
        cls.checkpoint_name = CHECKPOINT_PREFIX + cls.run_id
        cls.restored_name = RESTORED_PREFIX + cls.run_id

        if not cls.token:
            raise AssertionError("A read-only GITHUB_TOKEN is required")
        if not cls.repository or "/" not in cls.repository:
            raise AssertionError("GITHUB_REPOSITORY is malformed")
        if not cls.run_id.isdecimal() or cls.run_attempt < 1:
            raise AssertionError("Current Run ID/attempt is invalid")
        if len(cls.harness_sha) != 40 or any(c not in "0123456789abcdef" for c in cls.harness_sha):
            raise AssertionError("HARNESS_SHA must be a full lowercase commit SHA")
        if not cls.checkpoint_id.isdecimal() or not cls.restored_id.isdecimal():
            raise AssertionError("Current-run Artifact IDs are missing")
        if len(cls.checkpoint_digest) != 64 or len(cls.restored_digest) != 64:
            raise AssertionError("upload-artifact SHA-256 output is missing")

        cls.checkpoint_state = _assert_synthetic_checkpoint(
            os.environ["CHECKPOINT_DIRECTORY"], cls.harness_sha
        )
        cls.restored_state = _assert_synthetic_checkpoint(
            os.environ["RESTORED_DIRECTORY"], cls.harness_sha
        )
        if cls.checkpoint_state["identity"] != cls.restored_state["identity"]:
            raise AssertionError("Restore changed the immutable experiment identity")

        cls.live_run = _github_json(
            f"{API}/repos/{cls.repository}/actions/runs/{cls.run_id}", cls.token
        )
        cls.workflow_id = cls.live_run.get("workflow_id")
        if not cls.workflow_id:
            raise AssertionError("Live Run has no workflow_id")
        cls.live_workflow = _github_json(
            f"{API}/repos/{cls.repository}/actions/workflows/{cls.workflow_id}", cls.token
        )
        if cls.live_workflow.get("path") != WORKFLOW_PATH:
            raise AssertionError(f"Unexpected Workflow path: {cls.live_workflow.get('path')!r}")
        if str(cls.live_run.get("run_attempt")) != str(cls.run_attempt):
            raise AssertionError("Live Run attempt differs from GITHUB_RUN_ATTEMPT")
        if cls.live_run.get("head_sha") != cls.harness_sha:
            raise AssertionError("Live Run head SHA differs from this Harness SHA")
        repo_info = cls.live_run.get("repository") or {}
        cls.repository_id = repo_info.get("id")
        if cls.repository_id is None:
            raise AssertionError("Live Run metadata lacks repository ID")

        listing = _github_json(
            f"{API}/repos/{cls.repository}/actions/runs/{cls.run_id}/artifacts?per_page=100",
            cls.token,
        )
        artifact_items = listing.get("artifacts")
        if not isinstance(artifact_items, list):
            raise AssertionError("Live Run has no Artifact list")
        by_id = {str(item.get("id")): item for item in artifact_items}
        if cls.checkpoint_id not in by_id or cls.restored_id not in by_id:
            raise AssertionError("Checkpoint/Restored Artifacts do not belong to this Run")
        cls.checkpoint_artifact = by_id[cls.checkpoint_id]
        cls.restored_artifact = by_id[cls.restored_id]

        for artifact, expected_name, expected_digest in (
            (cls.checkpoint_artifact, cls.checkpoint_name, cls.checkpoint_digest),
            (cls.restored_artifact, cls.restored_name, cls.restored_digest),
        ):
            if artifact.get("name") != expected_name:
                raise AssertionError(f"Artifact name mismatch: {artifact.get('name')!r}")
            if artifact.get("expired") is not False:
                raise AssertionError("Current-run Artifact is expired")
            if not isinstance(artifact.get("size_in_bytes"), int) or artifact["size_in_bytes"] <= 0:
                raise AssertionError("Artifact size_in_bytes is missing/invalid")
            if _digest(artifact.get("digest", "")) != expected_digest:
                raise AssertionError("upload-artifact digest differs from the live API digest")
            owner = artifact.get("workflow_run") or {}
            if str(owner.get("id")) != cls.run_id or owner.get("head_sha") != cls.harness_sha:
                raise AssertionError("Artifact's workflow_run does not match the live Run/Harness")
            if str(owner.get("repository_id")) != str(cls.repository_id):
                raise AssertionError("Artifact's repository_id differs from the live Run")
            if str(owner.get("head_repository_id")) != str(cls.repository_id):
                raise AssertionError("Artifact's head_repository_id differs from the live Run")

        cls.provenance = {
            "repository": cls.repository,
            "repository_id": cls.repository_id,
            "run_ids": [cls.run_id],
            "artifact_ids": [cls.checkpoint_id, cls.restored_id],
            "artifact_run_map": {
                cls.checkpoint_id: cls.run_id,
                cls.restored_id: cls.run_id,
            },
            "artifact_digests": {
                cls.checkpoint_id: cls.checkpoint_digest,
                cls.restored_id: cls.restored_digest,
            },
            "artifact_names": {
                cls.checkpoint_id: cls.checkpoint_name,
                cls.restored_id: cls.restored_name,
            },
            "artifact_sizes": {
                cls.checkpoint_id: cls.checkpoint_artifact["size_in_bytes"],
                cls.restored_id: cls.restored_artifact["size_in_bytes"],
            },
            "run_metadata": {
                cls.run_id: {
                    "head_sha": cls.live_run["head_sha"],
                    "head_branch": cls.live_run["head_branch"],
                    "event": cls.live_run["event"],
                    "created_at": cls.live_run["created_at"],
                    "run_attempt": cls.run_attempt,
                    "workflow_id": cls.workflow_id,
                    "workflow_path": cls.live_workflow["path"],
                },
            },
            "commit_shas": {
                "baseline_sha": cls.checkpoint_state["identity"]["baseline_sha"],
                "candidate_sha": cls.checkpoint_state["identity"]["candidate_sha"],
                "harness_sha": cls.checkpoint_state["identity"]["harness_sha"],
            },
        }

    def _fake_api(self, *, run=None, artifacts=None):
        live_run = copy.deepcopy(self.live_run if run is None else run)
        live_artifacts = copy.deepcopy(
            [self.checkpoint_artifact, self.restored_artifact]
            if artifacts is None else artifacts
        )

        def get_json(url: str):
            if url.endswith(f"/actions/runs/{self.run_id}"):
                return live_run
            if url.endswith(f"/actions/workflows/{self.workflow_id}"):
                return copy.deepcopy(self.live_workflow)
            if url.endswith(f"/actions/runs/{self.run_id}/artifacts?per_page=100"):
                return {"artifacts": live_artifacts}
            raise AssertionError(f"Unexpected API URL: {url}")
        return get_json

    def test_current_run_artifacts_and_content_match_live_harness(self):
        self.assertEqual(str(self.live_run.get("id")), self.run_id)
        self.assertEqual(self.live_run.get("head_sha"), self.harness_sha)
        self.assertEqual(self.checkpoint_state["identity"]["harness_sha"], self.harness_sha)
        self.assertEqual(self.restored_state["identity"]["harness_sha"], self.harness_sha)
        self.assertEqual(self.provenance["commit_shas"]["harness_sha"], self.harness_sha)
        self.assertEqual(self.checkpoint_state["completed_pairs"], 0)
        self.assertEqual(self.restored_state["completed_pairs"], 0)
        result = verify_remote_provenance(self.provenance, expected_harness_sha=self.harness_sha)
        self.assertEqual(result["status"], "PASS", result["detail"])

    def test_wrong_run_sha_is_rejected(self):
        run = copy.deepcopy(self.live_run)
        run["head_sha"] = "f" * 40
        result = verify_remote_provenance(
            self.provenance, expected_harness_sha=self.harness_sha, get_json=self._fake_api(run=run)
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("live head_sha", result["detail"])

    def test_artifact_owned_by_another_run_is_rejected(self):
        artifacts = copy.deepcopy([self.checkpoint_artifact, self.restored_artifact])
        artifacts[0]["workflow_run"]["id"] = int(self.run_id) + 1
        result = verify_remote_provenance(
            self.provenance, expected_harness_sha=self.harness_sha,
            get_json=self._fake_api(artifacts=artifacts)
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("workflow_run ID", result["detail"])

    def test_wrong_digest_is_rejected(self):
        provenance = copy.deepcopy(self.provenance)
        provenance["artifact_digests"][self.checkpoint_id] = "0" * 64
        result = verify_remote_provenance(
            provenance, expected_harness_sha=self.harness_sha, get_json=self._fake_api()
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("digest mismatch", result["detail"])

    def test_wrong_name_is_rejected(self):
        provenance = copy.deepcopy(self.provenance)
        provenance["artifact_names"][self.checkpoint_id] = "wrong-artifact-name"
        result = verify_remote_provenance(
            provenance, expected_harness_sha=self.harness_sha, get_json=self._fake_api()
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("name mismatch", result["detail"])

    def test_wrong_size_is_rejected(self):
        provenance = copy.deepcopy(self.provenance)
        provenance["artifact_sizes"][self.checkpoint_id] += 1
        result = verify_remote_provenance(
            provenance, expected_harness_sha=self.harness_sha, get_json=self._fake_api()
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("size mismatch", result["detail"])

    def test_wrong_artifact_repository_is_rejected(self):
        artifacts = copy.deepcopy([self.checkpoint_artifact, self.restored_artifact])
        artifacts[0]["workflow_run"]["repository_id"] = int(self.repository_id) + 1
        result = verify_remote_provenance(
            self.provenance, expected_harness_sha=self.harness_sha,
            get_json=self._fake_api(artifacts=artifacts)
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("repository_id mismatch", result["detail"])


if __name__ == "__main__":
    unittest.main()
