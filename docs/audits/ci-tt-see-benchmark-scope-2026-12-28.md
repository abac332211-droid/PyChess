# Execution Record: TT/SEE CI Benchmark Scope

**Status:** IMPLEMENTED ON ISOLATED BRANCH — NOT MERGED — GITHUB ACTIONS VALIDATION PENDING  
**Date:** 2026-12-28  
**Repository:** `abac332211-droid/PyChess`  
**Branch:** `ci/tt-see-benchmark-scope-2026-12-28`  
**Baseline `main` SHA:** `46fb08640ad8aeb71535875b72ebea3f18b9b24b`  
**Implementation HEAD:** `ab922cbeb787b2e508a26f5b473573c7d04dac5e`  
**Tree SHA:** `8f0f4f82626354a52c026d96e62a864bcc3d546c`  
**Related plan:** `docs/plans/ci-tt-see-benchmark-scope-2026-12-28.md`  
**Related governance:** Issue #80

## 1. Objective and outcome

The TT-history and SEE-ordering performance measurement steps were previously unconditional steps in the `validate` matrix of `.github/workflows/educational-arrows-mvp.yml`. That workflow also supplies the required Python status checks and the browser-evidence job depends on `validate`.

The workflow now computes one shared benchmark-scope decision and applies it only to the two measurement steps.

**Outcome:** documentation-only and unrelated CI/documentation changes are statically classified to skip TT/SEE measurements. Relevant engine or benchmark-input changes retain the measurement path. The required validation jobs remain present.

## 2. Exact source provenance

| Item | Value |
|---|---|
| Baseline `main` commit | `46fb08640ad8aeb71535875b72ebea3f18b9b24b` |
| Baseline workflow Git blob | `b280f5dcef7259fd81cf01d45aed95aa05b1779e` |
| Implementation branch HEAD | `ab922cbeb787b2e508a26f5b473573c7d04dac5e` |
| Implementation Tree SHA | `8f0f4f82626354a52c026d96e62a864bcc3d546c` |
| Updated workflow Git blob | `20bf858957288c09c0aef1d55f717c79933cb5b4` |
| Plan commit | `e1966b56f0a036aa162b2f096ddff5a3fec22a65` |
| Plan Git blob | `8a38e99c5c3dc24aba47d61eb58686a04a1a94e4` |
| Android workflow Git blob on `main` | `3759691a0750a2a5a24f6f0e749bdd09ce6583ea` |

At implementation HEAD `ab922cbeb787b2e508a26f5b473573c7d04dac5e` (before this audit record was added), the branch was six commits ahead of `main`, zero commits behind it, and the compare endpoint reported exactly two changed files:

- `.github/workflows/educational-arrows-mvp.yml`
- `docs/plans/ci-tt-see-benchmark-scope-2026-12-28.md`

This audit record was added afterward as a separate documentation change.

The final implementation commit is unsigned (`verified=false`, reason: `unsigned`). No cryptographic signature is claimed.

## 3. Implementation details

The workflow adds a step named `Determine TT and SEE benchmark scope`, with step ID `benchmark_scope`.

For pull requests, the scope calculation compares the event's base SHA to the workflow event SHA. For pushes, it compares the `before` SHA to the current event SHA.

The two measurement steps are gated by the shared output:

- TT-history: `steps.benchmark_scope.outputs.run == 'true'`
- SEE-ordering: `matrix.python-version == '3.12' && steps.benchmark_scope.outputs.run == 'true'`

The measurements are considered relevant when the changed-file list contains at least one of:

- `engine.py`
- `pychess_engine/**`
- `tools/benchmark_tt_history.py`
- `tools/benchmark_see_ordering.py`
- `requirements-test.txt`

The diff uses `--no-renames` so a rename or deletion of a benchmark-relevant input is still visible as a changed relevant path.

### Event and uncertainty behavior

- `pull_request`: measure only when at least one benchmark-relevant input changed.
- `push`: compare the push's before/head commits; preserve the prior behavior for an initial push with an all-zero `before` SHA.
- `workflow_dispatch`: preserve the existing deliberate manual-dispatch behavior.
- Missing or invalid PR base SHA: skip measurements and report that scope cannot be verified.
- Unresolvable comparison commits or failed diff calculation: skip measurements and report the reason.
- Unrecognized event type: skip measurements.

A skipped measurement is not reported as a successful measurement. The step summary records the scope decision and reason.

## 4. Protection of required checks

No workflow-level `paths` or `paths-ignore` filters were added. The workflow triggers, permissions, matrix, validation job, and browser-evidence dependency remain unchanged.

The Ruleset `Protect main - Issue 43` (ID `30610450`) was read after the implementation and remained active. Its required status-check contexts were unchanged:

1. `Validate Python 3.11`
2. `Validate Python 3.12`
3. `Browser integration and evidence (Python 3.12)`
4. `Build PyChess APK and test on Android emulator`

The Android workflow was not modified. A documentation PR is still expected to run the required functional, browser, and Android validations; this change only prevents the two TT/SEE measurements from running when their relevant inputs are not changed.

## 5. Static and isolated logic validation

The gate logic was copied into an isolated temporary Git repository. No PyChess application code, benchmark script, chess engine, workflow, game, or measurement was executed.

| Scenario | Expected / observed decision |
|---|---|
| Documentation-only PR | `run=false` |
| Documentation plus workflow-file change | `run=false` |
| Relevant `pychess_engine/search.py` change | `run=true` |
| Missing PR base SHA | `run=false` |
| All-zero PR base SHA | `run=false` |
| Unresolvable nonzero PR base SHA | `run=false` |
| Initial push with all-zero `before` SHA | `run=true` (existing push behavior preserved) |
| Explicit `workflow_dispatch` | `run=true` (existing manual behavior preserved) |

The extracted Bash scope logic passed `bash -n`.

Repository read-back checks also confirmed:

- The workflow trigger and permission section is byte-for-byte unchanged from the baseline workflow.
- The TT and SEE steps contain the intended step-level conditions.
- The `validate` Python matrix remains present.
- The browser-evidence job remains present and still depends on `validate`.
- No workflow-level path filter was introduced.
- The Ruleset and required-check contexts were not modified.
- The Android workflow file on `main` is unchanged.

## 6. Execution and side-effect record

- GitHub Actions workflow runs for the implementation branch: none at the time of this record.
- No workflow was manually dispatched.
- No Fastchess run, match, tournament, SPRT, Elo evaluation, or TT/SEE performance measurement was launched.
- No changes were made to `main`, PR #74, Issue #80, Rulesets, branch protection, or repository permissions.
- No PR had been opened at the time this record was written.

## 7. Limitations and remaining verification

This is a static implementation record, not a GitHub Actions validation result.

Still pending:

1. Open a separate review PR for this CI-scope correction.
2. Confirm the GitHub Actions run uses this workflow revision and that both benchmark steps are skipped for the PR's changed-file set.
3. Confirm the required Python, browser, and Android checks appear under their original names and complete with recorded outcomes.
4. Only after the CI-scope correction is reviewed and merged should the separate documentation-policy PR be opened.
5. Do not merge the documentation-policy PR or claim policy adoption merely because its branch exists.

The current branch is not merged. The policy branch `docs/engineering-documentation-policy-2026-12-28` remains separate and unchanged.

## 8. Decision

**CI correction:** prepared on an isolated branch; static logic checks passed.  
**GitHub Actions proof:** pending.  
**Documentation-policy PR:** remains blocked until the CI correction is reviewed and merged.  
**PR #74:** unchanged and remains under its existing HOLD decision.

The workflow change is intentionally narrow: it gates only TT/SEE performance measurements while preserving the required validation jobs and their status-check identities.


## Addendum — Explicit per-run benchmark authorization

**Addendum date:** 2026-12-28  
**Related implementation branch:** `ci/tt-see-benchmark-scope-2026-12-28`  
**Earlier tested PR head:** `c5630367d19afa205135fd9591304312871d61ee`

### Why the design changed

The first implementation gated TT/SEE based on changed paths but still permitted automatic measurements for relevant `pull_request` or `push` events. It also allowed `workflow_dispatch` and first-push events without an explicit owner-bound authorization. This was not sufficient to satisfy Issue #80's explicit authorization requirement for performance measurements.

### Updated authorization model

The updated workflow is intended to:
- Deny TT/SEE measurements on every automatic `pull_request` and `push` event.
- Allow them only for `workflow_dispatch` when the triggering actor equals the current repository owner.
- Require the exact phrase `I_AUTHORIZE_TT_SEE_MEASUREMENTS_FOR_THIS_SHA`.
- Require a valid 40-character expected commit SHA equal to the workflow checkout SHA.
- Default the manual authorization input to `DENY`.
- Keep the Python, browser, and Android validation jobs available under their existing triggers and names.

The implementation uses `tools/benchmark_execution_authorization.py`; regression coverage is in `tests/test_benchmark_execution_authorization.py`.

### Verification boundary

The targeted unit tests exercise only the pure authorization decision and do not invoke benchmark code. GitHub Actions results for the amended PR head are required to validate integration. No workflow_dispatch, Fastchess, match, SPRT, Elo, TT measurement, or SEE measurement is authorized or launched by this amendment.

### Governance boundary

This change modifies the authorization gate for performance measurements. It must not be merged using the exceptional no-independent-review path in Issue #80, which explicitly excludes changes to authorization sources and governance controls. Independent review and normal applicable governance approval remain required.

The earlier run on head `c5630367d19afa205135fd9591304312871d61ee` proves only the documentation-PR skip behavior of that earlier implementation. It is not CI evidence for this amended implementation.


## Addendum 2 — Guard against unauthorized workflow re-runs

GitHub documents that `github.actor` identifies the original workflow actor and that reruns continue to use that actor's privileges even if `github.triggering_actor` differs. The authorization helper now requires **both** identities to equal `github.repository_owner`.

The workflow exports both values:
- `INITIAL_ACTOR: ${{ github.actor }}`
- `TRIGGERING_ACTOR: ${{ github.triggering_actor }}`

The helper rejects:
- a non-owner initial actor;
- a non-owner re-run initiator, even when the initial actor was the owner;
- an owner re-running a workflow whose original actor was not the owner.

The committed unit-test module now contains 15 test cases, including both re-run identity directions. These tests validate only the pure authorization decision and do not call any benchmark.

**Source basis:** GitHub Actions contexts reference, `github.actor` / `github.triggering_actor` properties: https://docs.github.com/en/actions/reference/workflows-and-actions/contexts

**Verification state:** the code and unit tests are committed on the isolated PR branch; GitHub Actions validation on the amended HEAD is pending. The earlier successful CI run belongs to the earlier HEAD and must not be reused as proof for this amendment.

## Addendum 3 — Functional validation precedes any authorized measurement

**Change commit:** `aed42e804cedff51b88accd75ca08a1ae3214a53`  
**Date:** 2026-12-29  

The TT-history and SEE-ordering measurement steps were moved to after the complete functional validation sequence in the Python matrix:

1. Python compilation
2. Unit tests
3. Engine self-test
4. Full evaluation and Zobrist verification
5. Perft suite
6. Only then, the owner-authorized TT/SEE measurement steps (still gated by the fail-closed authorization decision)

This is a fail-safer execution order. The authorization helper remains unchanged. No workflow_dispatch was submitted and no TT/SEE benchmark, match, Fastchess, SPRT, or Elo run was launched as part of this change.

**Verification boundary:** the ordering was checked statically in the updated workflow source. GitHub Actions validation for the updated PR HEAD is required and must be read back by exact SHA. This addendum is not a claim that the new CI run passed.

**Governance:** PR #81 changes the benchmark authorization control and remains ineligible for Issue #80's exceptional no-independent-review path. An actual independent review and applicable owner/maintainer approval remain mandatory before merge.

## Addendum 4 — Move measurement authorization to a trusted default-branch workflow

**Date:** 2026-12-29  
**Status:** IMPLEMENTED ON PR BRANCH; NOT YET DEPLOYED TO DEFAULT BRANCH  
**PR:** #81  

### Finding that invalidated the previous gate design

The earlier authorization helper and its call site lived inside the same `educational-arrows-mvp.yml` workflow that was being modified by the target PR. A pull-request branch could therefore change the workflow or helper that purported to authorize measurement. Read-back also confirmed that the current base `main` version of that workflow still contained unconditional TT/SEE measurement steps. The former in-workflow helper was not an independent trust source and is superseded by this addendum.

### Trusted-source design

1. The ordinary `educational-arrows-mvp.yml` workflow no longer contains TT/SEE execution steps or authorization inputs. It performs functional, browser, and required validation only. Its ordinary `workflow_dispatch` trigger, if used, does not run measurements.
2. A separate `.github/workflows/tt-see-authorized-measurements.yml` workflow listens only for the custom `repository_dispatch` event type `authorized_tt_see_measurements`.
3. GitHub documents that `repository_dispatch` runs using the last commit on the default branch and the default-branch ref, and that the workflow file must exist on the default branch. Thus after this PR is reviewed and merged, this workflow and its authorization code are sourced from protected `main`, not from the target SHA supplied in the event payload.
4. The workflow checks out its own policy source at `github.workflow_sha` into `trusted-policy` and runs the authorization helper from that checkout before checking out any target source.
5. The helper fails closed unless the event is `repository_dispatch`, repository and owner identities match this repository, `github.ref` is `refs/heads/main`, `github.workflow_ref` identifies this exact workflow on `main`, `github.ref_protected` is true, both original and triggering actors are the repository owner, the exact authorization phrase is supplied, and the target SHA is a full 40-character commit SHA.
6. The target SHA is intentionally independent of `github.workflow_sha`. The workflow source SHA identifies the trusted policy; the separately authorized target SHA identifies the code to measure.
7. Before target checkout or measurement, a trusted verifier fetches the check-run records for the exact target SHA and requires the latest run of each of the four currently active Ruleset-required contexts to be `completed/success`. Missing, stale-SHA, failed, skipped, queued, or in-progress checks fail closed.
8. Only after authorization and required-check verification does the workflow check out the exact target SHA into a separate `target` directory, verifies the checkout SHA, records the target Tree SHA and SHA-256 hashes of both benchmark scripts, and invokes the two target-version measurement scripts.
9. Both benchmark evidence payloads now include `target_sha` explicitly. The workflow run name and job summary identify both the trusted workflow source SHA and target SHA.

### Dispatch contract

The trusted workflow is not manually dispatched with `workflow_dispatch`. An authorized repository owner must intentionally call the GitHub `repository_dispatch` API from an owner-authenticated client, with event type `authorized_tt_see_measurements` and a client payload containing the exact `target_sha` and authorization phrase. A fine-grained token used for this API request needs repository Contents write permission; no token is stored in the repository or workflow. No dispatch request was made during this implementation.

### Verification and limitations

- The active Ruleset `Protect main - Issue 43` (ID `30610450`) was re-read and is still active on `refs/heads/main`. Its four required contexts were re-read and match the verifier's fixed list: `Validate Python 3.11`, `Validate Python 3.12`, `Browser integration and evidence (Python 3.12)`, and `Build PyChess APK and test on Android emulator`.
- The previous CI result for PR HEAD `3134b3c1b9f2c0801d4441258f238bbee6f27769` succeeded for all four required contexts; TT and SEE steps on that older in-workflow design were both `SKIPPED`, not measurements. The later architecture changes require fresh CI on their own exact HEAD.
- The new `repository_dispatch` controller cannot be proven as a trusted default-branch workflow until its file is present on `main`; GitHub's default-branch requirement is the basis of this trust boundary. Before merge, static source review and independent review are required. No claim is made that the trusted controller is already deployed.
- No `repository_dispatch` was sent; no TT History or SEE measurement, Fastchess run, match, SPRT, or Elo evaluation was executed.
- No changes were made to `main`, Ruleset `30610450`, branch protections, repository permissions, or settings.

### Governance decision

This PR changes the benchmark authorization source and workflow governance itself. It remains ineligible for Issue #80's exceptional no-independent-review path. Keep PR #81 Draft/HOLD until fresh required CI on the exact final HEAD, actual independent review of this trust-boundary design, and explicit PR-specific approval are recorded. A changed HEAD invalidates all prior CI and review evidence.

## Addendum 5 — Ruleset-bound CI provenance and independent approval verification

**Date:** 2026-12-29  
**Status:** IMPLEMENTED ON PR BRANCH; AWAITING FRESH CI AND INDEPENDENT REVIEW

### Required-check verification

The trusted verifier now reads the live Ruleset ID `30610450` and fails closed unless all of the following remain true:

- The Ruleset exists, is active, targets branches, and includes `refs/heads/main`.
- It has no bypass actors.
- Strict required-status-check policy is enabled.
- Its required contexts and GitHub Actions integration ID match the exact four reviewed entries:
  - `Validate Python 3.11`
  - `Validate Python 3.12`
  - `Browser integration and evidence (Python 3.12)`
  - `Build PyChess APK and test on Android emulator`
- For the requested target SHA, the newest check run for each context must originate from GitHub Actions integration ID `15368`, carry that exact `head_sha`, be `completed`, and conclude `success`. Missing, spoofed-app, stale-SHA, queued, in-progress, skipped, cancelled, timed-out, or failed results deny measurement.

The verifier records each check-run ID, status, conclusion, and app ID. It does not interpret SKIPPED as success.

### Independent review verification

Before target source checkout or measurement, the trusted verifier also:

- Finds a PR targeting `main` whose head SHA exactly equals the target SHA.
- Reads the PR review submissions.
- Requires a current `APPROVED` review by a GitHub `User` other than the PR author and repository owner, with the review's `commit_id` equal to the target SHA.
- Rejects bot reviews, author/owner self-approval, stale-SHA approvals, and approvals superseded by a later review from the same reviewer. A current independent `CHANGES_REQUESTED` review also blocks measurement.

This measurement-controller check is not an independent review itself and does not substitute for the human reviewer who must review PR #81.

### Regression coverage added

- Authorization-source tests: 24 cases covering event, actor, owner, repository, branch, workflow identity, protection signal, authorization phrase, and target/workflow SHA separation.
- Required-check / Ruleset / reviewer tests: 36 cases covering exact SHA and Actions app identity, latest-run precedence, skipped/in-progress/failure, active Ruleset and strict contexts, no bypass actors, independent human review, stale approval, bot/self-approval, and outstanding change requests.
- Workflow-structure tests: 9 cases proving that ordinary validation has no TT/SEE or authorization-helper command, the measurement controller is repository-dispatch-only, trusted policy checkout and authorization precede target checkout, all four checks and independent review are verified first, and benchmark commands are gated.
- No benchmark helper unit test or workflow-structure test invokes the engine, measurement scripts, matches, Fastchess, SPRT, or Elo.

### Explicit governance limitation

The live Ruleset read on 2026-12-29 showed `required_approving_review_count = 0`, while all four required Actions checks are active, strict, and have no bypass actors. No Ruleset change is made here, as required by scope. Consequently, GitHub's existing Ruleset does not itself enforce a human approval count for merging. PR #81 must remain Draft/HOLD, and a repository owner must not mark it ready or merge it until an actual independent reviewer has approved the exact final HEAD. The trusted measurement controller independently enforces an exact-SHA reviewer approval before any authorized measurement.

### Deployment boundary and remaining risks

- The ordinary validation workflow on the PR branch contains no TT/SEE measurement commands. The new controller and trusted policy source are on this PR branch and are not active on `main` until independently reviewed and merged.
- The current `main` version of `.github/workflows/educational-arrows-mvp.yml` was read and still has the earlier unguarded TT/SEE steps. This pre-existing default-branch exposure remains until the corrective PR is accepted and merged; no change was made directly to `main`.
- Other benchmark workflows (including Fastchess/SPRT-related workflows) were not modified or invoked. Their availability is outside the scope of this TT/SEE gate; they remain subject to their own authorization requirements.
- No `repository_dispatch` was sent. No target commit was checked out by the trusted controller. No TT History or SEE measurement, game, match, Fastchess, SPRT, or Elo run was executed.
- This PR's latest code changes invalidate all previous CI and review evidence. Fresh checks must complete on the new exact HEAD. Zero independent reviews are currently recorded.

### Decision

**HOLD — DO NOT MERGE.** The trust-boundary design is materially stronger but is not deployed on `main`, is not yet independently reviewed, and has not yet passed fresh CI on the final HEAD. This PR is ineligible for Issue #80's no-independent-review exception.
### Additional fail-closed review lifecycle cases

The exact-SHA review verifier now treats any latest human `CHANGES_REQUESTED` review on that SHA as a blocker, including a request from the PR author or repository owner. The author and owner remain ineligible as independent approvers. It accepts review targets only when the associated PR is open or already merged; closed-but-unmerged PRs are rejected. Regression coverage for these cases raises the verifier suite to 33 tests.
### Complete pagination for current-review state

The trusted review verifier now paginates every associated-PR and review-submission response (up to a hard 50-page bound). A truncated or over-limit response fails closed rather than silently omitting a later approval or change request. Two regression tests cover multi-page associated-PR and review retrieval; the verifier suite now contains 35 cases.
### Measurement artifact provenance

Both TT and SEE evidence payloads now carry `workflow_run_id` and `workflow_run_attempt` in addition to the target commit SHA, target Tree SHA, and trusted workflow source SHA. The controller summary records the same GitHub Actions run ID and attempt. This binds each future measurement artifact to both the exact code tested and the immutable policy source; no measurement run has been launched to validate this path.
### Root cause of the recorded CI failure and correction

Run `52459960639` failed in both Python 3.11 and 3.12 at `tests.test_verify_required_checks.RequiredCheckVerificationTests.test_exact_sha_independent_human_approval_is_accepted`. The test PR fixture represented a valid open PR but omitted GitHub's `state: open` metadata; the new fail-closed verifier correctly rejected that incomplete fixture. The production predicate was not weakened. The fixture was corrected to include `state: open`, `merged: false`, and `merged_at: null`; the corrected test passed in the later full educational workflow run `52460077534` on SHA `1c60087aac1f45a5af63a9d181e7610389fdc352`. The same logic now has explicit closed-unmerged and merged-PR tests.

The review gate was then strengthened to evaluate every associated PR for the exact SHA and to block if any associated PR has a current human change request. A regression test now proves that a change request in a second associated PR blocks an approval in the first. This additional test brings the verifier suite to 36 cases; it requires fresh CI on the latest HEAD.


## Addendum 6 — PR #81 execution on exact implementation HEAD

**Recorded:** 2026-12-29  
**Branch:** \`ci/tt-see-benchmark-scope-2026-12-28\`  
**Parent HEAD before implementation:** \`54fe72508af62c17d92635f66d0d8e5345bc6e1a\`  
**Tree SHA before implementation:** \`1e9df6ffb89a8b4fa6a6721b166384833cdfe2a7\`  
**Implementation commit:** \`f5eca7766c6f03f8ae21c8d8baef698eca775a11\`  
**Tree SHA after implementation:** \`a2cab519ddd4b8fc484d0b43978e09830028002a\`

### Committed changes

| File | Reason |
|---|---|
| \`tools/verify_required_checks.py\` | Verify each newest same-name check against its exact Check Suite and approved Actions workflow ID/path, repository, PR head/base and SHA; fail closed for missing, ambiguous, stale, incomplete and failed evidence. |
| \`tests/test_verify_required_checks.py\` | Add spoofed-workflow, wrong-path, unmatched/duplicate suite, wrong-SHA/repository/event, failed-workflow, latest-failure, and pagination cases; verifier module now has 47 tests. |
| \`tests/test_trusted_measurement_workflow.py\` | Assert required-check allowlist includes explicit workflow IDs/paths and Check Suite binding; workflow-structure module now has 10 tests. |

No workflow permissions, branch protection, Rulesets, repository permissions, secrets, or default-branch files were changed in the implementation commit.

### Checks on implementation SHA

- [Run 52469554669](https://github.com/abac332211-droid/PyChess/actions/runs/52469554669): completed \`success\` on the exact implementation SHA.
  - Python 3.11 job 162317650536: success; logs show 574 tests passed, compile/selftest/verify/perft completed.
  - Python 3.12 job 162317650812: success; logs show 574 tests passed, compile/selftest/verify/perft completed.
  - Browser job 162318782075: success; browser integration and evidence upload completed. Artifact ID \`18123715683\`.
  - No TT/SEE script step exists in this PR workflow version.
- [Run 52469554650](https://github.com/abac332211-droid/PyChess/actions/runs/52469554650): Android APK build, Android test APK build, 16 KiB alignment check, checksum and artifact upload succeeded; emulator instrumentation remained in progress at the record timestamp. Do not record this as a completed Android pass.
- The exact-SHA check-run list showed Python 3.11, Python 3.12 and Browser succeeded; Android remained in progress. The original SHA's successful checks are not carried forward as proof for this implementation SHA.
- Unit/static tests were executed as part of the PR's GitHub Actions run; no separate local execution is claimed.
- No TT/SEE measurement, Fastchess download, match/tournament, SPRT, Elo, \`repository_dispatch\`, or trusted controller workflow was invoked.

### Historical workflow exposure and rerun evidence

Current \`main\` still contains unguarded TT History and SEE commands in \`.github/workflows/educational-arrows-mvp.yml\` (lines 75/89/92/96 at inspection). The updated PR branch's corresponding workflow file contains neither benchmark command. This does not deactivate the old main definition.

Confirmed old executions:
- [Run 49369285568](https://github.com/abac332211-droid/PyChess/actions/runs/49369285568): on 2026-12-14, old educational workflow on \`559a128c660142498c34baf918503d50c98a4740\`. Step logs prove TT history passed under Python 3.11 and Python 3.12; SEE passed under Python 3.12.
- [Run 49369285532](https://github.com/abac332211-droid/PyChess/actions/runs/49369285532): same push/ref/SHA. Step logs prove Fastchess was downloaded and a fixed-node/fixed-time SPRT tournament ran successfully.

These are verified examples and not a complete enumeration of all historical run IDs. The records expose rerun endpoints; GitHub's documented 30-day rerun window means they may still be rerunnable on this record date. No rerun was invoked. A user with sufficient GitHub write access can re-execute an old workflow definition; a branch-only edit does not retroactively change that run's definition or erase its evidence.

### Workflow inventory reviewed on main

- \`educational-arrows-mvp.yml\`: TT history and SEE measurements; PR, selected push branches, manual dispatch.
- \`engine-ab-benchmark.yml\`: Fastchess and SPRT paired tournaments; selected push branch and manual dispatch.
- \`opponent-strength-calibration.yml\`: real-engine paired matches and full-matrix calibration; selected push branches/manual dispatch.
- \`opponent-strength-tuning.yml\`: exploratory and independent-confirmation matches; selected push branches/manual dispatch.
- \`search-depth-benchmark.yml\`: Quiescence and full-search A/B measurements; selected push branches, selected PR code paths and manual dispatch.
- \`tt-see-authorized-measurements.yml\`: intended new repository-dispatch-only controller on PR branch; not deployed on main.
- \`tt01-postmerge-validation.yml\`: exact-commit functional/perft validation; no match/TT/SEE command identified.
- \`android-apk.yml\`: APK build and Android instrumentation; no Fastchess, TT/SEE or engine match.

No historical run list was asserted exhaustive. No identified legacy run was deleted or rerun.

### AI reviewer and Ruleset state

Live review submissions for PR #81 are empty. The live Ruleset ID \`30610450\` is active and still requires the four check contexts from GitHub Actions integration \`15368\`, but its pull-request approval count is \`0\`. Thus no reviewer approval—human or AI—is enforced by current Ruleset configuration. No separate GitHub App or AI reviewer identity has actually submitted an approval for this PR.

GitHub Copilot code review may be configured as an independent reviewer if the account/repository has the feature: enable \`Allow Copilot to approve pull requests\` and \`Allow Copilot approvals to count toward merge requirements\` under repository \`Settings → Copilot → Code review\`, then set the main-branch Ruleset to require an approval and request Copilot review on the final SHA. These are owner-side actions and were not made. The review must be recorded by GitHub against the exact current commit; a new commit invalidates old review evidence. Copilot approvals are an opt-in/public-preview feature, so account availability still needs to be checked.

### Decision

**BLOCKED — DO NOT MERGE.** The check-source verification repair is committed; Python and browser CI passed on the implementation SHA. Android instrumentation and all required contexts had not yet completed at the record timestamp. Independent AI approval is absent and not enforced, the trusted controller is not active on main, and the old main-branch TT/SEE commands plus verified rerunnable historical runs remain. This PR is excluded from Issue #80's no-independent-review path because it changes the project's measurement authorization source itself.


## Addendum 7 — Corrections after live CI failures

**Date:** 2026-12-29  
**Reviewed PR HEAD before this documentation-only commit:** `615d30d4188599acf091d1b1da26d36da82c1726`

### Verified code and test corrections

The latest CI runs exposed concrete issues; they were not waived:

1. The independent-review loop previously stopped at the first acceptable approval. That could prevent it from seeing a later `CHANGES_REQUESTED` review by another reviewer or the PR author. The early exit was removed. The verifier now continues scanning all recognized current reviews and gives any current change request precedence over an approval.
2. The mocked GitHub API test built `Mock.side_effect` by appending to an iterator. It now builds a response list and assigns it once.
3. The PR metadata fixture now includes the required GitHub author identity.
4. The live Ruleset has `required_approving_review_count = 0`. The verifier no longer requires a duplicate Ruleset approval threshold: it validates that the value is a non-negative integer, while the separate exact-PR/exact-HEAD review check remains mandatory before measurements. No Ruleset or repository setting was changed.
5. A negative Ruleset approval count remains rejected by a regression test.

The exact-SHA review check recognizes an independent GitHub User or the exact GitHub Copilot reviewer account `copilot-pull-request-reviewer[bot]`. It rejects author/owner approval, stale-SHA approval, and any latest recognized `CHANGES_REQUESTED` review, including one from the PR author or owner. This is a measurement-time check; it is **not** a merge-required GitHub check.

### CI evidence and remaining status

- Earlier HEAD `6f337be173bc9c9432f25b62e011bf507e184ddd`: Python 3.11 and 3.12 failed on three test issues; Android was cancelled and Browser was skipped.
- HEAD `5a233894cd0888bbbaece41c66b04041ac904780`: rerun-attempt denial was added; the earlier test failures remained.
- HEAD `d61793ba0e00a8ab6e84d98e7389f20e00b7b1a2`: reviewer scanning and mock side-effect handling were corrected; CI then exposed the missing PR-author fixture.
- HEAD `44bfd18c364ec4b3746abd646c3e974f4b37f068`: PR-author fixture was corrected; CI then exposed a stale test that still expected zero Ruleset approvals to be rejected.
- HEAD `cac08e7b89a0615d2fb779c2a3f3428a44e5d23e`: redundant Ruleset approval-count requirement was removed; the stale negative test was corrected in the next commit.
- HEAD `615d30d4188599acf091d1b1da26d36da82c1726`: latest test correction. Fresh educational CI run `52479501952` and Android run `52479501975` were in progress when this record was prepared. No PASS is claimed for this HEAD yet.

No `repository_dispatch`, TT/SEE measurement, Fastchess, match, SPRT, Elo run, or other performance measurement was started during these corrections.

### Current decision

**HOLD — NOT READY TO MERGE.** The latest code addresses the observed defects, but the final exact-HEAD CI has not completed. No independent review is currently recorded on PR #81, and the AI approval is not configured as a merge-required Ruleset check. The trusted controller is still only on this PR branch until it is merged; this addendum does not claim it is active on `main`.
