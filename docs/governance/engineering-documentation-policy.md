# PyChess Engineering Documentation and Project Memory Policy

**Status:** PROPOSED — pending repository-owner review and merge  
**Policy scope:** Engineering plans, execution records, evidence, findings, and decisions  
**Related governance:** [Issue #80](https://github.com/abac332211-droid/PyChess/issues/80), [Issue #43](https://github.com/abac332211-droid/PyChess/issues/43), and [Main Branch Protection and Governance](../BRANCH_PROTECTION_AND_GOVERNANCE.md)

## 1. Purpose and governing principle

The PyChess repository is the project's engineering memory, not merely a source-code storage location.

It should preserve the important plans, implementation records, verification evidence, findings, and decisions needed for present and future contributors to determine:

- what was intended;
- what was actually changed or performed;
- which exact source revision and environment were examined;
- what the evidence establishes, and what it does not establish;
- which risks, limitations, and questions remain open; and
- why a material engineering or governance decision was made.

The governing principle is:

> Preserve not only what PyChess became, but also why it changed, what evidence justified each important change, and what remains unproven.

This policy establishes documentation and evidence practices. It does **not** grant permission to change code, run benchmarks or matches, change GitHub settings, bypass required checks, approve a pull request, or merge a pull request.

## 2. Relationship to existing governance

This policy complements, and does not replace:

- **Issue #80**, which defines the narrow exceptional merge path when an independent reviewer is unavailable, its PR-specific authorization requirements, and changes that are ineligible for that path;
- **Issue #43** and docs/BRANCH_PROTECTION_AND_GOVERNANCE.md, which record the protection and required-check controls for main; and
- any applicable benchmark-execution, release, security, or project-specific policy.

If a documentation practice appears to conflict with a safety, authorization, or merge requirement, the stricter applicable control governs. This document must not be interpreted as creating an exception to Issue #80 or changing the active GitHub Ruleset.

Publishing or merging this policy does not itself configure or verify GitHub permissions, Rulesets, required checks, branch protection, or an independent-review service.

## 3. Three distinct documentation records

Every significant engineering or governance task should maintain the following three records whenever practical and safe. They may be separate files or clearly separated sections linked by stable identifiers.

### 3.1 Plan — before execution

A plan should record:

- objective, problem statement, and intended outcome;
- scope, exclusions, affected components, and known file paths;
- dependencies, assumptions, and risks;
- permitted actions and explicit prohibitions;
- execution phases and expected outputs;
- acceptance criteria and required evidence;
- authorization requirements and the person or role authorized to grant them; and
- the date, author, status, and version or revision of the plan.

A plan is a statement of intent. It is not proof that work was performed, that a test passed, or that a change is approved.

### 3.2 Execution record — during and after work

An execution record should distinguish what was actually done from what was planned. Where applicable, it should include:

- completed, partially completed, not-started, and blocked tasks;
- the exact files and code paths inspected or changed;
- tests actually executed, with exact commands or workflow/check names and outcomes;
- skipped, unavailable, or unexecuted tests, explicitly labelled as such;
- findings, evidence references, and unresolved questions;
- source commit SHA and relevant Tree SHA;
- file Git blob SHAs and/or SHA-256 digests where useful;
- workflow ID or path, event, Run ID, run attempt, job/check names, and artifact identifiers;
- the checked-out/tested SHA, not merely the event SHA or PR description;
- relevant environment details when they materially affect reproducibility; and
- limitations, failed steps, and residual risks.

Do not describe a task as complete solely because a plan exists or a workflow is green. A skipped check is not a pass. A successful test proves only the behavior and scope that it actually exercised.

### 3.3 Decision record — when a decision is made

A material decision record should identify:

- the decision: approved, rejected, deferred, blocked, or another precisely defined outcome;
- the repository, issue/PR, affected scope, and exact commit SHA where applicable;
- the authorized decision-maker and the source/scope of their authority;
- the evidence and findings considered;
- conditions, assumptions, and residual risks accepted;
- tests or checks not run and why;
- the date of the decision; and
- conditions that invalidate or expire the decision, including a change to the reviewed SHA where relevant.

A plan does not prove execution. Execution does not by itself prove correctness. Successful tests do not constitute merge approval. A review report does not constitute an authorization unless the applicable decision-maker explicitly grants it.

## 4. Evidence traceability

Every significant engineering claim, finding, and decision must be traceable to its supporting evidence.

Use stable identifiers for material claims, findings, and evidence items when this improves navigation. A reader should be able to follow the chain:

**Decision → report/record → finding or claim → evidence → exact source file, commit, workflow run, artifact, or test.**

An evidence reference should include the fields needed to locate and verify it. Where applicable, record:

- evidence ID and concise description;
- evidence type and origin;
- repository and exact commit SHA;
- Tree SHA and file path/blob SHA where applicable;
- GitHub URL or other retrievable location;
- workflow file, workflow/run ID, run attempt, job, and check name;
- artifact ID, filename, size, and SHA-256 digest;
- collection and validation timestamps in ISO 8601 UTC;
- validation method, validator, and precise validation scope;
- the claim(s) the evidence supports; and
- limitations, missing context, or known provenance gaps.

Do not substitute a PR description, branch name, mutable URL, screenshot, summary, or filename for the exact source revision and evidence needed to support a claim.

A Git object ID or SHA-256 digest can help identify content and detect changes. A matching digest alone does **not** prove who created the content, where it originated, whether it is complete, whether the underlying test was valid, or whether an interpretation is correct. Provenance and semantic validity require their own evidence.

## 5. Evidence Lifecycle

Each evidence item should carry one clearly identified current lifecycle status:

| Status | Meaning | Required handling |
|---|---|---|
| COLLECTED | The evidence has been acquired and its reference recorded, but the stated validation has not yet been completed. | Preserve its origin and collection context. Do not treat it as validated proof. |
| VALIDATED | The evidence passed a defined validation method for an explicitly stated scope. | Record the method, validator, timestamp, scope, result, and limitations. Do not generalize beyond that scope. |
| SUPERSEDED | A newer or more applicable evidence item is authoritative for the specified question. | Link the replacing evidence and preserve the former status and historical value. Superseded does not mean false, deleted, or useless. |
| DISPUTED | A concrete concern exists about authenticity, completeness, provenance, interpretation, or relevance. | State the disputed aspect, reason, impact, and resolution needed. Do not rely on it as the sole support for a safety or approval gate while the dispute remains unresolved. |

These labels describe the current handling of an evidence item; they are not a claim that evidence passes through one mandatory linear sequence. Record material status changes as dated history rather than silently replacing earlier conclusions.

When a dispute is resolved, append the resolution and its new supporting evidence. Do not erase the fact that the item was previously disputed. When evidence is superseded, preserve the earlier item and identify what question the newer item replaces.

## 6. Findings, test outcomes, and uncertainty

A material finding should, where applicable, include:

- stable finding ID and severity;
- exact affected path, symbol, workflow, or configuration;
- exact source SHA and relevant line range or content fingerprint;
- observed behavior or evidence, separated from inference;
- security, correctness, reliability, or governance impact;
- reproduction or verification method;
- recommended remediation;
- regression tests required; and
- current state and closure evidence.

Use precise outcome terms. At minimum, distinguish:

- PASS: the stated acceptance criteria were met by evidence within the declared scope;
- FAIL: a required criterion was tested and failed;
- BLOCKED: a required condition or dependency prevents a valid conclusion;
- NOT TESTED: the relevant check was not executed;
- INCONCLUSIVE: the evidence is insufficient or does not distinguish the competing outcomes; and
- PARTIAL: only a clearly identified subset of the stated scope was completed.

Do not convert SKIPPED, missing, stale, unavailable, or unexecuted checks into PASS. Do not call an audit complete if its declared file, workflow, or evidence coverage is incomplete. State the denominator and the coverage status, for example: reviewed / partially reviewed / not reviewed.

Separate observed facts from interpretations, assumptions, and recommendations. Use qualified wording where a search was bounded. For example, use “not located in the examined artifacts” rather than claiming non-existence unless the search scope supports that stronger conclusion.

## 7. Non-destructive history and corrections

Historical records must not be silently overwritten, deleted, or rewritten merely to make the current narrative appear consistent.

When a material statement or conclusion needs correction, add a dated correction or superseding record that identifies:

1. the previous statement or result and where it appeared;
2. the reason it is being corrected;
3. the new evidence and exact source revision;
4. the corrected conclusion and its scope; and
5. whether earlier decisions must be revisited.

The current authoritative conclusion must be easy to identify, while preserving the earlier record and its historical context. This is a repository practice; it should not be misrepresented as cryptographic immutability or protection against every administrator-level history rewrite.

## 8. Selective publication and repository layout

Publish information with durable engineering or governance value, including:

- approved or materially relied-upon plans;
- significant findings and remediation records;
- reproducible verification results;
- provenance needed for future independent review;
- material decisions, authorizations, and accepted residual risks; and
- corrections that change an earlier conclusion.

Avoid committing repetitive logs, transient runner output, irrelevant generated files, secrets, credentials, private user data, or unnecessarily large binary artifacts. Prefer a stable artifact reference and digest where the artifact must remain outside Git. Confirm its retention and access conditions before relying on it.

A suggested layout is:

- docs/governance/ — project-wide policies and governance records;
- docs/plans/ — task plans and charters;
- docs/reviews/ or docs/audits/ — execution records, findings, and evidence indexes;
- docs/decisions/ — material decision records.

This layout is guidance, not a requirement to create empty directories or duplicate an existing authoritative record. Prefer extending a relevant existing document when doing so preserves clear ownership and history. Each audit or plan should link to related issues, PRs, reports, and decision records.

## 9. Publication safety

Documentation changes are repository changes and must receive a workflow and permission impact review before publication.

Before creating or updating a branch or opening a PR, inspect the current default-branch workflows and relevant reusable workflows for:

- push, pull_request, pull_request_target, workflow_dispatch, workflow_call, workflow_run, repository_dispatch, and other applicable triggers;
- branch filters, path filters, path-ignore rules, and event types;
- job-level and step-level conditions;
- scripts, reusable workflows, and actions invoked by the triggered jobs;
- permissions, token scopes, secrets exposure, artifact publication, and external side effects; and
- whether a documentation-only change nevertheless triggers tests, benchmarks, matches, deployments, or other costly/side-effecting work.

Do not assume a documentation-only PR is operationally inert. A workflow with a broad pull_request trigger and no relevant path filter may run for documentation changes. A push to a new branch may also trigger workflows if its branch filters match.

If publication would trigger a benchmark, match, SPRT/Elo evaluation, deployment, or other prohibited or unauthorized action, do not create the triggering PR or push. First establish a safe, separately reviewed trigger/path policy or obtain the explicit authorization required by the applicable policy. Record the blocker and the safe next step. Do not bypass a workflow, disable a required check, or alter repository settings merely to make documentation publication convenient.

Before publication, also:
- inspect the diff for secrets, tokens, credentials, private data, and unnecessary artifacts;
- keep documentation-only changes separate from application or governance-control changes where practical;
- avoid direct changes to protected branches;
- use a dedicated branch and PR when safe and appropriate; and
- record any CI run or side effect that actually occurred.

Publication does not authorize benchmarks, matches, code changes, permission changes, or merging.

## 10. Independent review and exceptional merge governance

Documentation and safe engineering work may continue when an independent reviewer is unavailable.

The absence of an independent reviewer must never be presented as independent approval. An implementer or assistant must not self-label its own work as an independent review or issue an independent-review PASS.

Any exceptional merge without an independent reviewer remains governed by **Issue #80**. In particular:
- the exact PR head SHA must be reviewed and rechecked immediately before merge;
- relevant tests must pass, and skipped/unexecuted checks remain not passed;
- a documented static review must be recorded separately from implementation as far as practicable;
- no unresolved critical blocker or material safety evidence gap may remain;
- residual risks and untested areas must be disclosed;
- the repository owner or explicitly authorized maintainer must give explicit PR-specific authorization; and
- the decision must be recorded as CONDITIONAL_APPROVAL_WITHOUT_INDEPENDENT_REVIEW, never as an independent-review pass.

Changes that Issue #80 makes ineligible for its exceptional path remain ineligible. This documentation policy does not expand that path or weaken any applicable benchmark authorization.

## 11. Policy ownership, review, and effectiveness

This policy should be reviewed when the repository's governance model, evidence tooling, CI architecture, or relevant authorization rules materially change.

Changes to this policy should be proposed and reviewed as documentation/governance changes, with their own exact-head provenance and publication-safety check.

**Effectiveness:** This file is a proposal until it is reviewed and merged through the repository's authorized process. Its presence on a working branch does not make it an adopted repository-wide rule. Adoption of this policy does not itself modify GitHub enforcement settings.

---

**Project principle:** The repository is PyChess's engineering memory. It must make the project's important changes, reasons, evidence, uncertainties, and decisions traceable without confusing documentation with proof or approval.
