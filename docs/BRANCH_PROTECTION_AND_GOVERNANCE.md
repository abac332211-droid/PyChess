# PyChess — Main Branch Protection and Governance

**Status:** the GitHub ruleset protecting `main` is active and its configuration was read back successfully on 27 December 2026. The controlled negative tests described in section 5 remain outstanding.

## 1. Purpose and authority

The `main` branch is the protected integration baseline. Changes must be proposed through pull requests and validated against the exact commit that GitHub will merge.

This policy does not authorize:
- merging any pull request;
- changing engine strength profiles, production settings, or release configuration;
- treating CI success as human approval or stable-release approval;
- deleting branches, rewriting history, or bypassing failed checks.

The repository owner retains release and merge authorization. This document records the active repository ruleset; it does not itself activate or modify GitHub settings.

## 2. Active protection for `main`

The following settings were read back from GitHub's repository ruleset API on 27 December 2026.

- **Ruleset:** `Protect main - Issue 43` (ID `30610450`).
- **Enforcement:** `active`.
- **Target:** `refs/heads/main`.
- **Bypass actors:** none configured. The connected identity's bypass mode was reported as `never`.
- **Pull requests:** required.
- **Required approving reviews:** `0`. This reflects the repository owner's decision not to require an independent human approval while no independent reviewer is available; automated CI is not human approval.
- **Review conversations:** all review threads must be resolved.
- **Required status checks:** the four exact checks listed in section 3, sourced from GitHub Actions (integration ID `15368`).
- **Up-to-date validation:** strict required-status-check policy is enabled; the PR branch must be up to date with the base branch.
- **Merge method:** squash only.
- **Force pushes / non-fast-forward updates:** prohibited.
- **Branch deletion:** prohibited.

These are configuration read-back facts, not proof that every restriction has been exercised successfully against a separate ordinary-contributor account. In particular, the negative tests in section 5 remain necessary before Issue #43 can be closed.

## 3. Exact required status-check names

The active ruleset requires these exact check names:

1. `Validate Python 3.11`
2. `Validate Python 3.12`
3. `Browser integration and evidence (Python 3.12)`
4. `Build PyChess APK and test on Android emulator`

The checks are bound to the GitHub Actions integration (ID `15368`). Names are case-sensitive; do not substitute workflow display names or approximate strings.

A successful run is meaningful only for the exact commit being considered for merge. Re-check the head SHA and all required check conclusions immediately before merging. A missing, pending, skipped, or failed required check must not be represented as a successful validation.

## 4. Checks that are not merge gates

The following remain research or measurement workflows and are not required merge checks under Issue #43:

- `Depth 5-8, single-PV versus selected-piece MultiPV`: performance measurement only; its workflow can report incomplete trials while remaining green.
- Opponent tuning, exploration, and confirmation runs: research evidence, not core application CI.
- Android emulator success: useful build/instrumentation evidence, but not physical-device release approval.

Do not add these workflows as required checks until their completeness and acceptance policies are separately defined.

## 5. Verification evidence and outstanding tests

### Completed configuration and CI evidence

1. GitHub API read-back confirms an active ruleset targeting exactly `refs/heads/main`, with ID `30610450`.
2. The read-back confirms the four required check names, GitHub Actions source, strict up-to-date validation, pull-request requirement, review-thread resolution, squash-only merging, no configured bypass actors, force-push prohibition, and branch-deletion prohibition.
3. The PR #77 head commit `3d4389f5a513f6c35d6fa4ab07258d7e926ce4ab` was previously checked against the four required status checks; all four were reported successful on that exact SHA at the time of verification. Re-run these checks if the PR head changes.
4. A verification report was posted to Issue #43: https://github.com/abac332211-droid/PyChess/issues/43#issuecomment-8113963094

### Not yet demonstrated

The following are **not tested / not verified** and must not be described as passed:

- A controlled PR demonstrates that a missing required check blocks merging.
- A controlled PR demonstrates that a failed required check blocks merging.
- An unresolved review conversation blocks merging.
- A non-admin ordinary contributor is unable to push directly to `main`, force-push, delete the branch, or bypass the ruleset.

No deliberately failing test PR or separate contributor-account test has been run. Retain the test PR URL and relevant GitHub rejection/audit evidence when these tests are performed. Close any test PR without merging unless the repository owner separately authorizes another disposition.

**Issue #43 must remain open until the outstanding negative tests are completed or the repository owner explicitly accepts their omission.**

## 6. Operational ownership and change control

- Keep protection policy changes in a dedicated PR, separate from application source changes.
- Any change to required check names must update this document and the GitHub ruleset in the same reviewed change window.
- If a required workflow is renamed, first confirm the new check name on a PR; do not temporarily weaken protection.
- Do not use benchmark/research workflows as substitutes for the four core checks.
- Keep CI evidence tied to the tested commit SHA.
- Branch protection configuration is repository administration, not a source-code setting. A committed document alone does not activate protection.

## 7. Scope and limitations

The active ruleset configuration has been read back successfully; the earlier statement that the connected GitHub integration could not read the protection configuration is obsolete and has been removed.

Configuration read-back does not replace behavioral testing. In particular, the absence of configured bypass actors and the connected identity's `never` bypass mode do not, by themselves, prove the effective permissions of every ordinary contributor. Complete the tests in section 5 before declaring the governance issue fully verified.
