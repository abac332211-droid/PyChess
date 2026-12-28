# Retirement of the legacy engine A/B workflow

**Status:** security fix proposed on a dedicated branch; not merged.

## Baseline

- Repository: `abac332211-droid/PyChess`
- Base: `main`
- Base SHA: `46fb08640ad8aeb71535875b72ebea3f18b9b24b`
- Workflow: `.github/workflows/engine-ab-benchmark.yml`

## Previous exposure

The previous workflow was triggered by both:
- Pushes to `research/engine-ab-baseline-2026-12-14`
- `workflow_dispatch`

Its benchmark job checked out the candidate, downloaded Fastchess, and ran fixed-nodes and fixed-time SPRT tournaments. The workflow therefore had a live execution path on pushes to the legacy research branch and on manual dispatch.

## Fail-closed change

The proposed retirement:
- Removes the legacy Push trigger entirely.
- Retains `workflow_dispatch` only as a visible retired-workflow entry point. Its only input is `DENY`.
- Adds a constant job-level `if: \${{ false }}` condition. No dispatch input can make the job run.
- Removes all checkout, dependency-install, Fastchess-download, tournament, and artifact-upload steps. The only remaining step is a non-executing sentinel inside the skipped job.
- Grants only `contents: read`.

## Verification contract

After review, verify without dispatching:
1. The workflow trigger YAML has no `push` entry.
2. The only trigger is `workflow_dispatch`.
3. The sole job has a constant false condition.
4. The workflow contains no Fastchess URL, download, executable invocation, tournament script, SPRT, or Elo command.
5. A push to the legacy branch does not list this workflow among triggered runs.
6. A manual dispatch, if performed by a maintainer solely to test the interface, should produce a skipped job with no runner allocation. This action is deliberately not performed as part of this change.

## Scope and safety

This branch is based directly on the current `main` SHA above. It does not alter `main`, PR #73, or PR #74. It does not download Fastchess, run a tournament, or modify any historical evidence. Merge authorization remains with the repository owner.
