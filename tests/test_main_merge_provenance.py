"""Regression tests for the actual main-merge-provenance workflow shell step.

These execute the extracted workflow command with deterministic fake GitHub API
responses. They do not call GitHub or launch any Actions workflow.
"""
from __future__ import annotations

import json
import os
import signal
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/main-merge-provenance.yml"
MERGE_SHA = "b" * 40
PR_HEAD_SHA = "a" * 40
TREE_SHA = "c" * 40
OTHER_TREE_SHA = "d" * 40
EDU_PATH = ".github/workflows/educational-arrows-mvp.yml"
ANDROID_PATH = ".github/workflows/android-apk.yml"
EDU_NAME = "educational-arrows-mvp"
ANDROID_NAME = "Android APK and emulator validation"
ANDROID_JOB = "Build PyChess APK and test on Android emulator"
INSTRUMENTATION_STEP = "Run instrumentation test on Android emulator"


def extract_workflow_shell() -> str:
    lines = WORKFLOW.read_text(encoding="utf-8").splitlines()
    step_marker = "      - name: Verify merged PR, source tree, and required checks"
    try:
        step_start = lines.index(step_marker)
    except ValueError as exc:
        raise AssertionError("provenance verification step was removed or renamed") from exc

    run_start = next(
        (index for index in range(step_start + 1, len(lines)) if lines[index] == "        run: |"),
        None,
    )
    if run_start is None:
        raise AssertionError("provenance verification step has no literal shell run block")

    block = []
    for line in lines[run_start + 1 :]:
        if line.startswith("      - name: "):
            break
        if line and not line.startswith("          "):
            raise AssertionError(f"unexpected YAML indentation inside shell block: {line!r}")
        block.append(line[10:] if line else "")
    script = textwrap.dedent("\n".join(block)).strip() + "\n"
    if "set -euo pipefail" not in script:
        raise AssertionError("provenance step must retain fail-fast shell options")
    return script


def passing_jobs() -> list[dict]:
    return [
        {"name": "Validate Python 3.11", "status": "completed", "conclusion": "success"},
        {"name": "Validate Python 3.12", "status": "completed", "conclusion": "success"},
        {
            "name": "Browser integration and evidence (Python 3.12)",
            "status": "completed",
            "conclusion": "success",
        },
    ]


def run_record(
    run_id: int,
    name: str,
    path: str,
    run_number: int,
    *,
    run_attempt: int = 1,
    event: str = "pull_request",
    head_sha: str = PR_HEAD_SHA,
    status: str = "completed",
    conclusion: str | None = "success",
    created_at: str = "2026-12-31T08:00:00Z",
    run_started_at: str | None = "2026-12-31T08:01:00Z",
    head_branch: str = "fix/main-merge-provenance-workflow-runs-2026-12-31",
) -> dict:
    return {
        "id": run_id,
        "name": name,
        "path": path,
        "workflow_id": 445295036 if path == EDU_PATH else 446603194,
        "run_number": run_number,
        "run_attempt": run_attempt,
        "head_sha": head_sha,
        "head_branch": head_branch,
        "event": event,
        "status": status,
        "conclusion": conclusion,
        "created_at": created_at,
        "run_started_at": run_started_at,
    }


def base_fixture() -> dict:
    return {
        "prs": [
            {
                "number": 103,
                "title": "provenance regression fixture",
                "html_url": "https://github.com/abac332211-droid/PyChess/pull/103",
                "base": {"ref": "main"},
                "merged_at": "2026-12-31T09:00:00Z",
                "merge_commit_sha": MERGE_SHA,
                "head": {"ref": "fix/main-merge-provenance-workflow-runs-2026-12-31", "sha": PR_HEAD_SHA},
            }
        ],
        "trees": {MERGE_SHA: TREE_SHA, PR_HEAD_SHA: TREE_SHA},
        "runs": [
            run_record(1100, EDU_NAME, EDU_PATH, 1418),
            run_record(1200, ANDROID_NAME, ANDROID_PATH, 881),
        ],
        "jobs": {
            "1100": {"jobs": passing_jobs()},
            "1200": {
                "jobs": [
                    {
                        "name": ANDROID_JOB,
                        "status": "completed",
                        "conclusion": "success",
                        "steps": [
                            {"name": "Run instrumentation test on Android emulator", "conclusion": "success"}
                        ],
                    }
                ]
            },
        },
        "files": [{"filename": "src/main.py"}],
    }


FAKE_GH = r'''#!/usr/bin/env bash
set -euo pipefail
route=""
for arg in "$@"; do
  case "$arg" in /repos/*) route="$arg" ;; esac
done
[[ -n "$route" ]] || { echo "missing API route" >&2; exit 2; }
repo_prefix="/repos/abac332211-droid/PyChess"
fixture="$PROVENANCE_FIXTURE"
case "$route" in
  "$repo_prefix"/commits/*/pulls\?*)
    jq '.prs' "$fixture"
    ;;
  "$repo_prefix"/git/commits/*)
    sha="${route##*/}"
    tree="$(jq -r --arg sha "$sha" '.trees[$sha] // ""' "$fixture")"
    has_jq=false
    for arg in "$@"; do [[ "$arg" == "--jq" ]] && has_jq=true; done
    if [[ "$has_jq" == true ]]; then
      printf '%s\n' "$tree"
    else
      jq -n --arg tree "$tree" '{tree:{sha:$tree}}'
    fi
    ;;
  "$repo_prefix"/actions/runs\?*)
    jq '{workflow_runs:.runs}' "$fixture"
    ;;
  "$repo_prefix"/actions/runs/*/jobs\?*)
    run_id="${route#"$repo_prefix"/actions/runs/}"
    run_id="${run_id%%/*}"
    jq --arg id "$run_id" '.jobs[$id] // {jobs:[]}' "$fixture"
    ;;
  "$repo_prefix"/pulls/*/files\?*)
    jq '.files' "$fixture"
    ;;
  *)
    echo "unexpected API route: $route" >&2
    exit 2
    ;;
esac
'''


class MainMergeProvenanceWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not shutil.which("jq") or not shutil.which("bash"):
            raise unittest.SkipTest("workflow regression test requires bash and jq (present on GitHub ubuntu-latest)")
        cls.workflow_shell = extract_workflow_shell()

    def execute_workflow(self, fixture: dict) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory(prefix="pychess-provenance-") as temporary:
            temp = Path(temporary)
            bin_dir = temp / "bin"
            bin_dir.mkdir()
            fixture_path = temp / "fixture.json"
            fixture_path.write_text(json.dumps(fixture), encoding="utf-8")

            gh_path = bin_dir / "gh"
            gh_path.write_text(FAKE_GH, encoding="utf-8")
            gh_path.chmod(0o755)

            git_path = bin_dir / "git"
            git_path.write_text(f"#!/bin/sh\nprintf '%s\\n' '{MERGE_SHA}'\n", encoding="utf-8")
            git_path.chmod(0o755)

            sleep_path = bin_dir / "sleep"
            sleep_path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            sleep_path.chmod(0o755)

            env = os.environ.copy()
            env.update(
                {
                    "PATH": str(bin_dir) + os.pathsep + env.get("PATH", ""),
                    "GITHUB_SHA": MERGE_SHA,
                    "GITHUB_REPOSITORY": "abac332211-droid/PyChess",
                    "GITHUB_STEP_SUMMARY": str(temp / "summary.md"),
                    "GH_TOKEN": "fixture-token",
                    "PROVENANCE_FIXTURE": str(fixture_path),
                }
            )
            process = subprocess.Popen(
                ["bash", "-e", "-o", "pipefail", "-c", self.workflow_shell],
                cwd=ROOT,
                env=env,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
            try:
                stdout, stderr = process.communicate(timeout=15)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                stdout, stderr = process.communicate()
                raise AssertionError(
                    "provenance workflow test command timed out\n" + stdout + stderr
                )
            return subprocess.CompletedProcess(
                process.args, process.returncode, stdout, stderr
            )

    def assert_rejected(self, fixture: dict, message: str) -> None:
        result = self.execute_workflow(fixture)
        self.assertNotEqual(result.returncode, 0, msg=result.stdout + result.stderr)
        self.assertIn(message, result.stdout + result.stderr)

    def test_squash_merge_accepts_different_commit_sha_when_git_tree_is_identical(self):
        fixture = base_fixture()
        self.assertNotEqual(MERGE_SHA, PR_HEAD_SHA)
        result = self.execute_workflow(fixture)
        self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
        self.assertIn("identical source tree", result.stdout)

    def test_rejects_merge_when_git_tree_differs_from_tested_pr_head(self):
        fixture = base_fixture()
        fixture["trees"][PR_HEAD_SHA] = OTHER_TREE_SHA
        self.assert_rejected(fixture, "Merged main tree differs")

    def test_failed_rerun_attempt_is_newer_than_successful_first_attempt(self):
        fixture = base_fixture()
        first_attempt = run_record(1100, EDU_NAME, EDU_PATH, 1418, run_attempt=1)
        latest_attempt = run_record(
            1101, EDU_NAME, EDU_PATH, 1418, run_attempt=2,
            status="completed", conclusion="failure",
        )
        fixture["runs"] = [first_attempt, latest_attempt, fixture["runs"][1]]
        fixture["jobs"]["1100"] = {"jobs": passing_jobs()}
        fixture["jobs"]["1101"] = {"jobs": passing_jobs()}
        self.assert_rejected(fixture, "Required Actions job did not pass")

    def test_rejects_python_311_missing_from_newest_run_instead_of_falling_back(self):
        fixture = base_fixture()
        older = run_record(
            1099, EDU_NAME, EDU_PATH, 1417,
            created_at="2026-12-31T08:00:00Z",
            run_started_at="2026-12-31T08:10:00Z",
        )
        newest = run_record(
            1101, EDU_NAME, EDU_PATH, 1418,
            created_at="2026-12-31T08:05:00Z",
            run_started_at=None,
        )
        fixture["runs"] = [older, newest, fixture["runs"][1]]
        fixture["jobs"]["1099"] = {"jobs": passing_jobs()}
        fixture["jobs"]["1101"] = {"jobs": passing_jobs()[1:]}
        self.assert_rejected(fixture, "Expected exactly one required job, found 0: Validate Python 3.11")

    def test_failed_newest_run_is_not_masked_by_older_success(self):
        fixture = base_fixture()
        older = run_record(1099, EDU_NAME, EDU_PATH, 1417, run_started_at="2026-12-31T08:10:00Z")
        newest = run_record(
            1101, EDU_NAME, EDU_PATH, 1418,
            status="completed", conclusion="failure",
            created_at="2026-12-31T08:05:00Z", run_started_at=None,
        )
        fixture["runs"] = [older, newest, fixture["runs"][1]]
        fixture["jobs"]["1099"] = {"jobs": passing_jobs()}
        fixture["jobs"]["1101"] = {"jobs": passing_jobs()}
        self.assert_rejected(fixture, "Required Actions job did not pass")

    def test_in_progress_newest_run_is_not_masked_by_older_success(self):
        fixture = base_fixture()
        older = run_record(1099, EDU_NAME, EDU_PATH, 1417, run_started_at="2026-12-31T08:10:00Z")
        newest = run_record(
            1101, EDU_NAME, EDU_PATH, 1418,
            status="in_progress", conclusion=None,
            created_at="2026-12-31T08:05:00Z", run_started_at=None,
        )
        fixture["runs"] = [older, newest, fixture["runs"][1]]
        fixture["jobs"]["1099"] = {"jobs": passing_jobs()}
        fixture["jobs"]["1101"] = {"jobs": passing_jobs()}
        self.assert_rejected(fixture, "Required Actions job did not pass")

    def test_rejects_workflow_sha_mismatch(self):
        fixture = base_fixture()
        fixture["runs"][0]["head_sha"] = "e" * 40
        self.assert_rejected(fixture, "No matching workflow run found for required workflow")

    def test_rejects_wrong_workflow_event(self):
        fixture = base_fixture()
        fixture["runs"][0]["event"] = "push"
        self.assert_rejected(fixture, "No matching workflow run found for required workflow")

    def test_rejects_same_sha_from_a_different_head_branch(self):
        fixture = base_fixture()
        fixture["runs"][0]["head_branch"] = "unrelated-branch"
        self.assert_rejected(
            fixture,
            "No matching workflow run found for required workflow: educational-arrows-mvp",
        )

    def test_rejects_matching_run_missing_workflow_id_instead_of_falling_back(self):
        fixture = base_fixture()
        older = run_record(1099, EDU_NAME, EDU_PATH, 1417)
        newest = run_record(1101, EDU_NAME, EDU_PATH, 1418)
        del newest["workflow_id"]
        fixture["runs"] = [older, newest, fixture["runs"][1]]
        self.assert_rejected(
            fixture,
            "Matching Actions run is missing workflow_id, run_number or run_attempt",
        )

    def test_newest_owner_run_with_wrong_path_does_not_fall_back_to_older_success(self):
        fixture = base_fixture()
        older = run_record(1099, EDU_NAME, EDU_PATH, 1417)
        newest = run_record(1101, EDU_NAME, EDU_PATH, 1418)
        newest["path"] = ".github/workflows/unrelated.yml"
        fixture["runs"] = [older, newest, fixture["runs"][1]]
        fixture["jobs"]["1099"] = {"jobs": passing_jobs()}
        fixture["jobs"]["1101"] = {"jobs": passing_jobs()}
        self.assert_rejected(
            fixture,
            "Newest run for workflow ID 445295036 has unexpected name/path",
        )

    def test_workflow_names_and_paths_match_their_owning_sources(self):
        workflow_text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn(
            'expected_workflows["Validate Python 3.11"]="educational-arrows-mvp"',
            workflow_text,
        )
        self.assertIn(
            'expected_workflows["Validate Python 3.12"]="educational-arrows-mvp"',
            workflow_text,
        )
        self.assertIn(
            'expected_workflows["Browser integration and evidence (Python 3.12)"]="educational-arrows-mvp"',
            workflow_text,
        )
        self.assertIn(
            'expected_workflows["Build PyChess APK and test on Android emulator"]="Android APK and emulator validation"',
            workflow_text,
        )

        self.assertIn('expected_workflow_ids["educational-arrows-mvp"]="445295036"', workflow_text)
        self.assertIn('expected_workflow_ids["Android APK and emulator validation"]="446603194"', workflow_text)

        if not (ROOT / EDU_PATH).is_file() or not (ROOT / ANDROID_PATH).is_file():
            self.skipTest("owner workflow files are absent from this focused local fixture")
        educational = (ROOT / EDU_PATH).read_text(encoding="utf-8")
        android = (ROOT / ANDROID_PATH).read_text(encoding="utf-8")
        self.assertTrue(educational.startswith(f"name: {EDU_NAME}\n"))
        self.assertTrue(android.startswith(f"name: {ANDROID_NAME}\n"))
        self.assertIn('name: Validate Python ${{ matrix.python-version }}', educational)
        self.assertIn('python-version: ["3.11", "3.12"]', educational)
        self.assertIn('name: Browser integration and evidence (Python 3.12)', educational)
        self.assertIn(f"name: {ANDROID_JOB}", android)
        self.assertIn(f"name: {INSTRUMENTATION_STEP}", android)

    def test_newest_owner_run_with_wrong_name_does_not_fall_back_to_older_success(self):
        fixture = base_fixture()
        older = run_record(1099, EDU_NAME, EDU_PATH, 1417)
        newest = run_record(1101, EDU_NAME, EDU_PATH, 1418)
        newest["name"] = "unrelated-workflow"
        fixture["runs"] = [older, newest, fixture["runs"][1]]
        fixture["jobs"]["1099"] = {"jobs": passing_jobs()}
        fixture["jobs"]["1101"] = {"jobs": passing_jobs()}
        self.assert_rejected(
            fixture,
            "Newest run for workflow ID 445295036 has unexpected name/path",
        )

    def test_rejects_wrong_required_job_name(self):
        fixture = base_fixture()
        fixture["jobs"]["1100"]["jobs"][0]["name"] = "Validate Python 3.11 (renamed)"
        self.assert_rejected(
            fixture,
            "Expected exactly one required job, found 0: Validate Python 3.11",
        )

    def test_rejects_failed_android_instrumentation_for_code_pr(self):
        fixture = base_fixture()
        fixture["jobs"]["1200"]["jobs"][0]["steps"][0]["conclusion"] = "failure"
        self.assert_rejected(fixture, "Android instrumentation did not pass")

    def test_rejects_skipped_android_instrumentation_for_code_pr(self):
        fixture = base_fixture()
        fixture["jobs"]["1200"]["jobs"][0]["steps"][0]["conclusion"] = "skipped"
        self.assert_rejected(fixture, "Android instrumentation did not pass")

    def test_rejects_ambiguous_duplicate_android_instrumentation_steps(self):
        fixture = base_fixture()
        fixture["jobs"]["1200"]["jobs"][0]["steps"].append(
            {"name": INSTRUMENTATION_STEP, "conclusion": "failure"}
        )
        self.assert_rejected(fixture, "Expected exactly one Android instrumentation step")


if __name__ == "__main__":
    unittest.main()
