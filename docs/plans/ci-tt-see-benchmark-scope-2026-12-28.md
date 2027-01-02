# Plan: Scope TT/SEE CI Measurements to Relevant Changes

**Status:** BLOCKED — IMPLEMENTED ON PR BRANCH; FINAL MERGE GATES REMAIN  
**Date:** 2026-12-28  
**Repository:** `abac332211-droid/PyChess`  
**Target branch:** `ci/tt-see-benchmark-scope-2026-12-28`  
**Baseline main SHA:** `46fb08640ad8aeb71535875b72ebea3f18b9b24b`  
**Related work:** Proposed `docs/governance/engineering-documentation-policy.md` on `docs/engineering-documentation-policy-2026-12-28`  
**Related governance:** Issue #80 — Continue Development Without Weakening Merge Safety

## Objective

Prevent the TT-history and SEE-ordering performance measurement steps in `.github/workflows/educational-arrows-mvp.yml` from running on pull requests that do not change their relevant engine or benchmark inputs, including documentation-only pull requests.

## Scope

- Keep the workflow-level triggers unchanged.
- Keep the `validate` matrix jobs and their names unchanged.
- Keep the `browser-evidence` job and dependency unchanged.
- Keep the four required Ruleset status-check contexts unchanged.
- Gate only the TT-history and SEE-ordering benchmark steps.
- Determine scope from the changed files for pull-request and push events.
- Preserve existing explicit `workflow_dispatch` behavior.
- Fail closed for measurements if a pull-request or push diff cannot be established, and report that the benchmark scope was unknown rather than calling it a pass.

## Benchmark-relevant inputs

Run the measurements when a change touches at least one of:

- `engine.py`
- `pychess_engine/**`
- `tools/benchmark_tt_history.py`
- `tools/benchmark_see_ordering.py`
- `requirements-test.txt`

A change limited to documentation, CI configuration, Android/web assets, or unrelated files must not run these two performance measurements.

## Safety constraints

- Do not add workflow-level path filters; they could cause required checks to remain absent or pending.
- Do not skip or rename the `validate` or `browser-evidence` jobs.
- Do not change required-check configuration, Rulesets, branch protection, permissions, or the workflow triggers.
- Do not dispatch or run any workflow, benchmark, match, Fastchess, SPRT, or Elo measurement as part of this task.
- Do not modify `main`, PR #74, or the existing documentation-policy branch.
- Do not open a PR until static verification confirms that the two measurements are conditionally skipped for documentation-only changes and that required jobs remain structurally present.

## Acceptance criteria

1. The TT and SEE steps have explicit step-level conditions using one shared, auditable scope decision.
2. Documentation-only PR changes resolve to `run=false` for both measurements.
3. Changes to benchmark-relevant inputs resolve to `run=true`.
4. A manual `workflow_dispatch` preserves the current deliberate manual-run behavior.
5. If a comparison SHA or diff cannot be resolved, the measurements are skipped and the summary identifies the scope as unknown.
6. The required job names and workflow triggers are unchanged.
7. All four required Ruleset contexts remain structurally supplied by the existing Python and Android workflows.
8. The implementation is read back from GitHub and reviewed at its resulting commit SHA.
9. No workflow or benchmark is executed during implementation.

## Planned deliverables

- This plan, committed before implementation.
- A narrowly scoped update to `.github/workflows/educational-arrows-mvp.yml`.
- An execution record documenting exact commit/blob SHAs, static checks performed, and limitations.

## Approval boundary

This task authorizes preparation of the isolated branch and its implementation commits only. It does not authorize merging, changing repository enforcement, or launching performance measurements.


## Amendment — Explicit benchmark authorization required

**Amendment date:** 2026-12-28

During review, the initial changed-path gate was found insufficient for Issue #80: it still allowed automatic TT/SEE measurements on relevant pull-request or push changes without an explicit per-run authorization.

The implementation scope is therefore strengthened:

- All automatic `pull_request` and `push` events must skip TT/SEE performance measurements, regardless of changed paths.
- `workflow_dispatch` is the only permitted measurement entry point.
- Manual execution requires the repository owner as the triggering actor, the exact phrase `I_AUTHORIZE_TT_SEE_MEASUREMENTS_FOR_THIS_SHA`, and a user-supplied full commit SHA matching `github.sha` exactly.
- The authorization input defaults to `DENY`.
- The first-push all-zero `before` SHA no longer has a run-allowing exception.
- Functional Python, Browser, and Android validation jobs remain automatic and unchanged.
- A committed unit-test module covers authorization decisions without invoking the engine or performance scripts.

This amendment supersedes the initial plan's changed-file rule and prior preservation of automatic/manual benchmark behavior. It is a safety-strengthening change required to align the implementation with Issue #80.


## Amendment 2 — Re-run identity must also be owner-bound

**Amendment date:** 2026-12-28

A review of GitHub's documented `github.actor` and `github.triggering_actor` semantics showed that a workflow re-run can be initiated by a different user while retaining the original actor's privileges. The authorization gate therefore checks both identities:

- `github.actor` (the original workflow actor) must equal `github.repository_owner`.
- `github.triggering_actor` (the current actor, including a re-run initiator) must also equal `github.repository_owner`.

A re-run by a non-owner is denied even when the original workflow was started by the owner. A re-run by the owner of a workflow initially started by a non-owner is also denied.

The committed regression suite covers both directions. The expected number of authorization unit tests is now 15.

## Amendment — Trusted-source authorization architecture (2026-12-29)

This amendment supersedes the earlier plan text that preserved measurement execution through the validation workflow's `workflow_dispatch` path.

- The ordinary Python/browser validation workflow must contain no TT/SEE execution step and no measurement-authorization input. Manual dispatch of that workflow is validation-only.
- TT/SEE measurements may be invoked only through a separate `repository_dispatch` controller workflow that is loaded from the default branch. GitHub's documented `repository_dispatch` semantics set the run ref and SHA to the default branch and require the workflow file to exist there.
- The trusted controller checks out and executes its policy helper from `github.workflow_sha` before it checks out the target commit. The target SHA is a distinct payload value and must never supply the authorization helper or workflow source.
- The gate requires the canonical repository, protected `main` ref, exact workflow path on `main`, repository-owner original actor and triggering actor, exact authorization phrase, and full target SHA.
- A trusted verifier must confirm all four current Ruleset-required check contexts are completed successfully on the exact target SHA; SKIPPED, missing, failed, queued, in-progress, or differently bound check runs are denial conditions.
- The target commit is checked out only after the trust gate and required-check verifier pass. The workflow records target SHA, Tree SHA, and benchmark script hashes before executing the scripts.
- The controller will not be operational until its workflow file has been independently reviewed and merged to the protected default branch. Do not invoke the repository-dispatch API as part of PR validation or implementation work.

No Ruleset changes, benchmark dispatches, measurements, matches, Fastchess, SPRT, or Elo runs are included in this plan amendment.

## Implementation detail — independent source, CI verifier, and review gate

The PR branch implementation now separates validation and measurement:

- `.github/workflows/educational-arrows-mvp.yml` keeps its normal PR/push and validation-only manual trigger, but contains no TT/SEE scripts and no benchmark-authorization helper.
- `.github/workflows/tt-see-authorized-measurements.yml` is triggered only by `repository_dispatch: authorized_tt_see_measurements`. The event must run from protected `main`; the workflow checks out its own policy at `github.workflow_sha` before it looks at target source.
- The authorization helper denies unless repository, owner, protected ref, workflow path/ref, both actor identities, explicit phrase, and full target SHA all match the trusted contract.
- The required-check verifier reads the live Ruleset and then requires the latest GitHub Actions check run for each exact required context, app ID, and target SHA to be completed/success. It also requires an independent human APPROVED review of a PR targeting main whose head SHA is exactly the target; author/owner/bot/stale reviews and unresolved current change requests do not qualify.
- Target checkout and measurement steps occur only after authorization, live Ruleset validation, four exact-SHA required checks, and the independent review gate. Tree SHA and script SHA-256 values are recorded before measurements; results include trusted workflow source SHA and target SHA/tree provenance.

**Important rollout condition:** the controller is inert while it exists only on this PR branch. It will not become the trusted default-branch controller until this PR is independently reviewed and merged. The current main workflow was read and still contains the previous TT/SEE measurement steps; no direct change to main or Ruleset is made in this task. This makes timely independent review of PR #81 important, but does not justify skipping that review.


## Execution addendum — exact workflow provenance, legacy exposure, and review blockers

**Recorded:** 2026-12-29  
**Implementation commit:** \`f5eca7766c6f03f8ae21c8d8baef698eca775a11\`  
**Implementation tree:** \`a2cab519ddd4b8fc484d0b43978e09830028002a\`

### Required-check source verification

The required-check verifier now binds the newest same-name / same-SHA / GitHub Actions-app check run to exactly one Actions workflow run using the check run's \`check_suite.id\` and the workflow run's \`check_suite_id\`. It then requires the live, reviewed workflow ID and path for each required context, the canonical repository ID, the exact target SHA, \`pull_request\` event, successful completed workflow run, and the exact PR head SHA targeting \`main\`. Missing, duplicate, ambiguous, untrusted, stale, failed, incomplete, or newer failing evidence denies the check. Public Actions run metadata is read without expanding \`GITHUB_TOKEN\` permissions.

Allowlisted sources read from GitHub:
- Python 3.11, Python 3.12, Browser evidence: workflow ID \`445295036\`, \`.github/workflows/educational-arrows-mvp.yml\`.
- Android APK/emulator: workflow ID \`446603194\`, \`.github/workflows/android-apk.yml\`.
- Repository ID: \`1488040509\`; GitHub Actions integration ID: \`15368\`.

Files changed in implementation commit:
- \`tools/verify_required_checks.py\`: source allowlist, Check Suite ↔ workflow-run binding, PR/repository/SHA checks, strict latest-run handling, workflow-run pagination and richer provenance output.
- \`tests/test_verify_required_checks.py\`: 11 additional fail-closed / pagination scenarios; 47 verifier tests in this module.
- \`tests/test_trusted_measurement_workflow.py\`: explicit assertion of workflow-source binding; 10 workflow-structure tests in this module.

### Verification evidence on implementation HEAD

- GitHub Actions run [52469554669](https://github.com/abac332211-droid/PyChess/actions/runs/52469554669), workflow \`educational-arrows-mvp.yml\`, head \`f5eca7766c6f03f8ae21c8d8baef698eca775a11\`: completed successfully. Both Python jobs passed; each log reports \`Ran 574 tests\` and \`OK\`. Compile, selftest, evaluation/Zobrist verification and perft passed in Python 3.11 and 3.12. Browser integration/evidence job also completed successfully and uploaded artifact ID \`18123715683\`.
- Android run [52469554650](https://github.com/abac332211-droid/PyChess/actions/runs/52469554650), same head: APK and Android test APK builds passed; 16 KiB native-library alignment passed; APK checksum and upload passed. Emulator instrumentation was still in progress at the time of this record. This is not a completed Android pass.
- The four check contexts were all present on the exact implementation SHA. At the recorded time, Python 3.11, Python 3.12, and Browser were completed/success; Android was still in progress. Previous-HEAD checks are stale and are not treated as evidence for a newer SHA.
- The changed PR version of \`educational-arrows-mvp.yml\` contains neither TT nor SEE measurement commands. No TT/SEE, Fastchess, match, SPRT, Elo, benchmark, \`repository_dispatch\`, or measurement controller was run by this task.
- The workflow-structure tests and unit tests were executed by GitHub Actions. No separate local run is claimed.

### Main-branch and historical rerun finding

The live \`main\` file \`.github/workflows/educational-arrows-mvp.yml\` still contains unguarded commands:
- \`python tools/benchmark_tt_history.py\`
- \`python tools/benchmark_see_ordering.py\`

Therefore the change on this PR branch does not remove the main-branch trigger path or the old workflow definition. A successful push on a selected research branch can still run the old workflow definition. A run started under the old definition can be re-run without changing its original commit/ref while GitHub's rerun window remains open.

Verified historical examples:
- [Actions run 49369285568](https://github.com/abac332211-droid/PyChess/actions/runs/49369285568), 2026-12-14, old educational workflow at SHA \`559a128c660142498c34baf918503d50c98a4740\`: TT History step succeeded in Python 3.11 and 3.12; SEE step succeeded in Python 3.12.
- [Actions run 49369285532](https://github.com/abac332211-droid/PyChess/actions/runs/49369285532), same commit/date, old \`engine-ab-benchmark.yml\`: Fastchess download and paired fixed-node/fixed-time SPRT tournament steps completed successfully.

These are confirmed examples, not a claim that every historical run ID has been exhaustively enumerated. Both run records expose GitHub rerun URLs. GitHub documents that a run may be re-run within 30 days; the above runs remain inside that window on 2026-12-29. No rerun was requested or executed. See [GitHub Actions: Re-running workflows and jobs](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/re-run-workflows-and-jobs).

Main workflow inventory reviewed:
- \`educational-arrows-mvp.yml\`: TT/SEE steps; broad PR, selected push branches and manual dispatch.
- \`engine-ab-benchmark.yml\`: Fastchess A/B and SPRT; selected push branch and manual dispatch.
- \`opponent-strength-calibration.yml\`: paired real-engine calibration and full matrix; selected pushes and manual dispatch.
- \`opponent-strength-tuning.yml\`: exploratory/confirmation paired matches; selected pushes and manual dispatch.
- \`search-depth-benchmark.yml\`: Quiescence/search A/B measurements; selected pushes, relevant-code PR paths, and manual dispatch.
- \`tt-see-authorized-measurements.yml\`: new isolated controller, repository-dispatch-only; not active until deployed on \`main\`.
- \`tt01-postmerge-validation.yml\`: pinned functional/perft validation branch, no Fastchess or TT/SEE measurement command found.
- \`android-apk.yml\`: Android build/instrumentation, not an engine strength/performance match.

The legacy exposure cannot be closed from this PR branch alone. Safely disabling old triggers, removing old measurement steps on \`main\`, or restricting write/re-run capability requires an independently reviewed deployment and/or owner-side GitHub action. No such action was taken.

### Independent AI review and deployment boundary

No independent AI review identity or actual SHA-bound AI approval is recorded for PR #81. The available GitHub connection is not an independent reviewer identity. The PR has no review submissions. The live Ruleset has the four required check contexts but reports \`required_approving_review_count = 0\`; it does not currently enforce any human or AI review.

GitHub Copilot code review is a possible native reviewer, but repository approval settings and account/plan eligibility were not verified or changed in this task. GitHub documents a separate setting to allow Copilot approvals to count toward merge requirements; this capability is opt-in/public-preview and must be deliberately enabled. A review request that only produces a comment is not equivalent to an approval. Until an actual independent approval on the exact final SHA is visible and enforced by repository settings, the AI review gate is not met.

The measurement controller is still branch-only and cannot be trusted as a deployed main-branch policy source. No \`repository_dispatch\` was sent. Its default-branch trust behavior remains unproven at runtime until an independent review and controlled deployment make it present on \`main\`; this does not authorize an early merge.

### Decision and remaining work

**BLOCKED — DO NOT MERGE.** The source-verification repair is committed, and Python/browser validation passed on the implementation SHA, but the Android emulator job was still running at record time. More importantly, the independent AI review/approval gate is not configured or enforced, the default-branch controller is not deployed, and the old \`main\` TT/SEE commands and rerunnable historical runs remain.

Before this PR can be reconsidered:
1. An independent reviewer (preferably Copilot with approval capability enabled and configured for all files) must review the exact final SHA.
2. The owner must configure GitHub to require an approval for PRs to \`main\` if this is to be an enforced merge gate; the current Ruleset approval count is zero. This is an owner action, not performed here.
3. The legacy measurement routes and old rerun window must be contained through a separately reviewed and controlled main-branch deployment. Do not re-run the listed historical runs.
4. All four required checks must finish successfully on the final post-documentation HEAD.
5. Only after the above can the trusted controller's main-source behavior be tested through an explicitly authorized, separately approved operational process. This task intentionally does not do so.
