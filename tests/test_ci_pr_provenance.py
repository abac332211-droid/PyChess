import unittest

from tools.ci_pr_provenance import derive_provenance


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
                ["oldbase", "head123"],
            )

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
