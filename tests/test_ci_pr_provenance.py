import subprocess
import tempfile
import unittest
from pathlib import Path

from tools.ci_pr_provenance import _git_is_ancestor, derive_provenance


class PullRequestProvenanceTests(unittest.TestCase):
    def test_uses_checked_out_merge_commit_not_stale_event_metadata(self):
        event = {
            "pull_request": {
                "number": 19,
                "head": {"sha": "head123"},
                "base": {"sha": "base456"},
                "merge_commit_sha": "stale789",
            }
        }

        result = derive_provenance(
            event,
            "tested000",
            ["base456", "head123"],
        )

        self.assertEqual(result["pr_merge_sha"], "tested000")
        self.assertEqual(result["pr_event_merge_sha"], "stale789")
        self.assertEqual(result["pr_merge_parent_base_sha"], "base456")
        self.assertEqual(result["pr_merge_parent_head_sha"], "head123")
        self.assertEqual(result["pr_merge_verified"], "true")
        self.assertEqual(result["tested_ref_kind"], "pull_request_merge")

    def test_rejects_checkout_with_unexpected_merge_parents(self):
        event = {
            "pull_request": {
                "number": 19,
                "head": {"sha": "head123"},
                "base": {"sha": "base456"},
                "merge_commit_sha": "stale789",
            }
        }

        with self.assertRaisesRegex(RuntimeError, "not the expected synthetic merge commit"):
            derive_provenance(
                event,
                "wrong000",
                ["base456", "otherhead"],
            )

    def test_accepts_advanced_base_only_when_event_base_is_verified_ancestor(self):
        event = {
            "pull_request": {
                "number": 32,
                "head": {"sha": "head123"},
                "base": {"sha": "eventbase"},
                "merge_commit_sha": "stale789",
            }
        }

        result = derive_provenance(
            event,
            "tested000",
            ["advancedbase", "head123"],
            base_is_ancestor=True,
        )

        self.assertEqual(result["pr_base_sha"], "eventbase")
        self.assertEqual(result["pr_merge_parent_base_sha"], "advancedbase")
        self.assertEqual(result["pr_merge_parent_head_sha"], "head123")
        self.assertEqual(result["pr_merge_verified"], "true")
        self.assertEqual(
            result["pr_metadata_source"],
            "pull_request_event_base_ancestor_verified",
        )

    def test_rejects_disconnected_base_even_when_merge_head_matches(self):
        event = {
            "pull_request": {
                "number": 32,
                "head": {"sha": "head123"},
                "base": {"sha": "unrelatedbase"},
            }
        }

        with self.assertRaisesRegex(RuntimeError, "not the event base or a verified descendant"):
            derive_provenance(
                event,
                "tested000",
                ["mergebase", "head123"],
                base_is_ancestor=False,
            )

    def test_git_ancestry_verifier_accepts_ancestor_and_rejects_unrelated_history(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)

            def git(*args):
                return subprocess.check_output(
                    ["git", *args], cwd=repo, text=True, stderr=subprocess.DEVNULL
                ).strip()

            git("init", "-q")
            git("config", "user.name", "Provenance test")
            git("config", "user.email", "provenance-test@example.invalid")
            (repo / "tracked.txt").write_text("base\n", encoding="utf-8")
            git("add", "tracked.txt")
            git("commit", "-m", "base")
            event_base = git("rev-parse", "HEAD")

            (repo / "tracked.txt").write_text("advanced\n", encoding="utf-8")
            git("commit", "-am", "advance base")
            merge_parent_base = git("rev-parse", "HEAD")

            git("checkout", "--orphan", "unrelated")
            git("rm", "-rf", ".")
            (repo / "other.txt").write_text("unrelated\n", encoding="utf-8")
            git("add", "other.txt")
            git("commit", "-m", "unrelated root")
            unrelated = git("rev-parse", "HEAD")

            self.assertTrue(_git_is_ancestor(event_base, merge_parent_base, cwd=repo))
            self.assertFalse(_git_is_ancestor(unrelated, merge_parent_base, cwd=repo))

    def test_branch_checkout_is_not_misreported_as_a_pr_merge(self):
        result = derive_provenance(
            {},
            "branch000",
            ["parent111"],
            {
                "number": 19,
                "head": {"sha": "branch000"},
                "base": {"sha": "base456"},
                "merge_commit_sha": "oldmerge",
            },
        )

        self.assertEqual(result["pr_head_sha"], "branch000")
        self.assertEqual(result["pr_merge_sha"], "")
        self.assertEqual(result["pr_event_merge_sha"], "oldmerge")
        self.assertEqual(result["pr_merge_verified"], "false")
        self.assertEqual(result["tested_ref_kind"], "branch_checkout")


if __name__ == "__main__":
    unittest.main()
