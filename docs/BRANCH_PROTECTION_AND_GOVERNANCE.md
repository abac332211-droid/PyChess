# PyChess — Main Branch Protection and Governance

**Status:** implementation policy for Issue #43. This document is not evidence that GitHub settings have been activated.

## 1. Purpose and authority

The `main` branch is the protected integration baseline. Changes must be proposed through pull requests and validated against the exact commit that GitHub will merge.

This policy does not authorize:
- merging any pull request;
- changing engine strength profiles, production settings, or release configuration;
- treating CI success as human approval or stable-release approval;
- deleting branches, rewriting history, or bypassing failed checks.

The repository owner retains release and merge authorization. No merge is performed by this change.

## 2. Required protection for `main`

Configure a GitHub branch protection rule or an equivalent active ruleset targeting exactly `main`.

| Control | Required setting |
|---|---|
| Pull request integration | Require changes to be proposed through a pull request; ordinary contributors must not push directly to `main`. |
| Required status checks | Require all four checks in section 3. |
| Up-to-date validation | Strict checks: require the PR branch to be up to date with `main` before merge. A merge queue is acceptable only if it validates the exact queued merge candidate with equivalent checks. |
| Review conversations | Require all review conversations to be resolved. |
| Force pushes | Disabled. |
| Branch deletion | Disabled. |
| Human approvals | Do not require a human approval while no independent reviewer is available, as explicitly decided by the repository owner in the 19 December 2026 comment on Issue #43. Do not describe automated checks as human approval. Revisit this setting when an independent reviewer becomes available. |
| Bypass | Keep the bypass actor list empty where rulesets support it. Do not grant ordinary contributors bypass permissions. Document any unavoidable administrator-level exception and verify effective behavior. |
| Administrator enforcement | Enforce applicable protection requirements for administrators where supported. |

For a personal-owner repository, GitHub's branch-protection API does not support the organization-only push-restriction lists. The pull-request requirement and effective access controls must therefore be tested rather than assuming that an unavailable restriction setting exists.

## 3. Exact required status-check names

Configure these exact job/check names; do not substitute workflow display names or approximate strings.

1. `Validate Python 3.11`
2. `Validate Python 3.12`
3. `Browser integration and evidence (Python 3.12)`
4. `Build PyChess APK and test on Android emulator`

Source workflows on the baseline:
- `.github/workflows/educational-arrows-mvp.yml` defines the Python matrix job and browser evidence job.
- `.github/workflows/android-apk.yml` defines the Android emulator job.

Before saving the protection rule, confirm that all four names have actually appeared as checks on a recent pull request and bind each check to the expected GitHub Actions app/source where GitHub offers that choice. Check names are case-sensitive.

A skipped or absent required check must not be treated as evidence of a successful validation. If a workflow is intentionally not applicable to a change, resolve that policy explicitly rather than silently removing a required check.

## 4. Checks that are not merge gates

The following remain research or measurement workflows and are not required merge checks under Issue #43:

- `Depth 5-8, single-PV versus selected-piece MultiPV`: performance measurement only; its workflow can report incomplete trials while remaining green.
- Opponent tuning, exploration, and confirmation runs: research evidence, not core application CI.
- Android emulator success: useful build/instrumentation evidence, but not physical-device release approval.

Do not add these workflows as required checks until their completeness and acceptance policies are separately defined.

## 5. Verification protocol

Do not mark Issue #43 complete until all of the following evidence is retained:

1. Read-back evidence (GitHub API response or settings screenshot) showing an active rule/ruleset targeting `main`.
2. Read-back evidence showing the four exact required check names, strict up-to-date validation, conversation resolution, force-push disabled, and deletion disabled.
3. A controlled test pull request from a non-admin account demonstrates that:
   - merging is blocked while a required check is missing;
   - merging is blocked when a required check fails;
   - merging is blocked while a review conversation remains unresolved;
   - a direct push to `main` is rejected for an ordinary contributor;
   - force-push and branch deletion are rejected for an ordinary contributor.
4. Bypass actors and administrator exceptions are documented. No ordinary contributor may bypass the rule.
5. The test PR is closed without merging, unless the repository owner separately authorizes another disposition.

Do not claim the negative tests passed merely because the protection settings appear in a screenshot. Retain the test PR URL and the relevant GitHub response or audit evidence.

## 6. Operational ownership and change control

- Keep protection policy changes in a dedicated PR, separate from application source changes.
- Any change to required check names must update this document and the GitHub rule in the same reviewed change window.
- If a required workflow is renamed, first confirm the new check name on a PR; do not temporarily weaken protection.
- Do not use benchmark/research workflows as substitutes for the four core checks.
- Keep CI evidence tied to the tested commit SHA.
- Branch protection configuration is repository administration, not a source-code setting. A committed document alone does not activate protection.

## 7. Current implementation limitation

The GitHub connection used for this task reports repository `admin` permission, but its installed-app token does not have the GitHub `Administration: write` permission required by the branch-protection API. The branch-protection read endpoint also returns HTTP 403 (`Resource not accessible by integration`). Consequently, this connection cannot safely read back or activate the rule. Repository-owner action through GitHub settings or an authorized Administration-scoped connection is required.

Until that configuration is activated and read back, the status of `main` protection must be reported as **NOT VERIFIED / NOT COMPLETE**.
