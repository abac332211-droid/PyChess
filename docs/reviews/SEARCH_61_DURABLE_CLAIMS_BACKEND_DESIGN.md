# SEARCH-61 Durable Claims — implementation-ready backend design

**Decision: BLOCKED — no production backend is deployed or proven.**  
The existing `tools/search61_durable_claims.py` is only a fail-closed HTTP client. Its fake transactional store tests are unit tests, not evidence of atomicity, persistence, or fencing between independent GitHub-hosted runners.

## 1. Decision between GitHub Git References and a transactional service

### GitHub reference ledger

A deterministic branch name such as `refs/heads/search61-claims/<operation_key>` is attractive because the GitHub REST API creates references and returns a conflict when a reference cannot be created. The reference creation endpoint documents `201`, `409`, and `422` outcomes; reference updates are explicitly rewritable and deletion has its own endpoint. See the GitHub REST Git References documentation: https://docs.github.com/en/rest/git/refs.

A branch ruleset can restrict creations, updates, and deletions for a name pattern, and GitHub documents that only bypass actors may perform the restricted operation. See https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets.

This does **not** make Git references a complete lease service:
- A unique create can be used as an atomic *initial reservation primitive*, but concurrency behavior must still be stress-tested with simultaneous create attempts; documentation does not specify a full transactional contract for claim lifecycles.
- Ref protection is an administrator-configured policy, not intrinsic immutability. It must be observed live, and no bypass actor may be able to update/delete claim refs.
- A protected immutable claim ref cannot itself be updated for heartbeat, checkpoint, lease expiry, or state transitions.
- A separate mutable pointer introduces a stale-writer problem: a runner that lost its lease still has a valid GitHub write token unless some trusted service validates its current fencing epoch before authorizing the write.
- A ref cannot independently authenticate the actual Actions Run or inspect its Workflow, Artifact expiry, or Artifact digest. A client-written JSON field is only an assertion.
- Immutable refs can serve as an append-only audit mirror, but they do not by themselves provide atomic ownership transfer, expiry-aware leases, or process fencing.

**Conclusion:** GitHub refs are suitable as an optional immutable audit mirror or as a single-shot create-once reservation experiment. They are not accepted as the authoritative cross-runner lease backend for SEARCH-61.

### External transactional service (recommended)

Use a small HTTPS service backed by PostgreSQL. PostgreSQL is authoritative for claim ownership, lifecycle and fencing; GitHub is the identity and evidence authority. Use GitHub Actions OIDC for short-lived authentication, and independently verify the Run and Artifact through GitHub's REST API. GitHub's OIDC token includes claims such as `repository_id`, `run_id`, `run_attempt`, `event_name`, `workflow_ref`, `workflow_sha`, `sha`, and `job_workflow_ref`: https://docs.github.com/en/actions/reference/security/oidc.

The service must fail closed if it cannot validate the token, fetch the Run, confirm the Workflow path, inspect the Artifact, or commit the database transaction.

## 2. Identity and canonical operation key

Canonical JSON uses UTF-8, sorted object keys, compact separators, and rejects NaN. Compute:

```text
operation_key = SHA256(canonical_json({
  schema: "search61-operation/v2",
  repository_id,
  experiment_id,
  operation_id,
  batch_id
}))
```

Keep repository full name as display metadata, but key by immutable numeric repository ID. Bind every claim to:
- repository ID and full name;
- experiment ID, operation ID, batch ID, operation key;
- baseline SHA, candidate SHA, Harness SHA;
- workflow ID, workflow path/ref/SHA, event name and Git ref;
- Run ID, Run attempt, Run SHA and OIDC subject;
- command SHA-256 and final frozen config SHA-256;
- checkpoint Artifact ID, GitHub digest, downloaded SHA-256 and manifest SHA-256 when resuming.

The service must never trust supplied `GITHUB_*` fields by themselves. They are cross-checks against signed OIDC claims and the GitHub Run API response.

## 3. PostgreSQL schema

Use one authoritative operation row and an append-only event journal. Suggested minimum schema:

```sql
CREATE TABLE search61_claims (
  claim_id UUID PRIMARY KEY,
  repository_id BIGINT NOT NULL,
  repository_full_name TEXT NOT NULL,
  experiment_id CHAR(64) NOT NULL,
  operation_id TEXT NOT NULL,
  batch_id TEXT NOT NULL,
  operation_key CHAR(64) NOT NULL UNIQUE,
  baseline_sha CHAR(40) NOT NULL,
  candidate_sha CHAR(40) NOT NULL,
  harness_sha CHAR(40) NOT NULL,
  workflow_id BIGINT NOT NULL,
  workflow_path TEXT NOT NULL,
  run_id BIGINT NOT NULL,
  run_attempt INTEGER NOT NULL,
  run_sha CHAR(40) NOT NULL,
  command_sha256 CHAR(64) NOT NULL,
  config_sha256 CHAR(64) NOT NULL,
  status TEXT NOT NULL CHECK (status IN
    ('CLAIMED','RUNNING','INTERRUPTED','RESUMING','COMPLETED','FAILED')),
  lease_owner TEXT NOT NULL,
  lease_epoch BIGINT NOT NULL CHECK (lease_epoch >= 1),
  lease_expires_at TIMESTAMPTZ NOT NULL,
  checkpoint_artifact_id BIGINT,
  checkpoint_digest CHAR(64),
  checkpoint_manifest_sha256 CHAR(64),
  resumed_from_claim_id UUID REFERENCES search61_claims(claim_id),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  completed_at TIMESTAMPTZ
);

CREATE TABLE search61_claim_events (
  claim_id UUID NOT NULL REFERENCES search61_claims(claim_id),
  sequence BIGINT NOT NULL,
  event_type TEXT NOT NULL,
  lease_epoch BIGINT NOT NULL,
  run_id BIGINT NOT NULL,
  payload JSONB NOT NULL,
  previous_sha256 CHAR(64) NOT NULL,
  event_sha256 CHAR(64) NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (claim_id, sequence),
  UNIQUE (event_sha256)
);
```

Database controls:
- The service role has SELECT/INSERT/UPDATE on claim rows but no DELETE privilege.
- The event journal is INSERT/SELECT only; add a trigger that rejects UPDATE and DELETE even for accidental service code paths.
- Keep schema-owner/migration credentials outside the runtime service.
- Use WAL-backed backups and point-in-time recovery; alert on restore or audit-chain discontinuity.
- Retain terminal claims indefinitely for the experiment record; do not recycle a claim key.

## 4. API contract

All endpoints require a valid short-lived GitHub OIDC bearer token with audience restricted to this service. All writes require an idempotency key. Return `Cache-Control: no-store`.

### `POST /v1/claims`

Request body:
```json
{
  "schema": "search61-durable-claim/v2",
  "identity": {
    "repository_id": 1488040509,
    "repository": "abac332211-droid/PyChess",
    "experiment_id": "<64-hex>",
    "operation_id": "fixed-nodes-640",
    "batch_id": "batch-0001",
    "baseline_sha": "<40-hex>",
    "candidate_sha": "<40-hex>",
    "harness_sha": "<40-hex>",
    "workflow_id": 468838041,
    "workflow_path": ".github/workflows/search-61-resume-validation.yml",
    "command_sha256": "<64-hex>",
    "config_sha256": "<64-hex>"
  },
  "run": {
    "run_id": 123456789,
    "run_attempt": 1,
    "run_sha": "<40-hex>",
    "event_name": "workflow_dispatch",
    "ref": "refs/heads/benchmark/search-61-equal-resource-strength-2026-12-25"
  }
}
```

Service algorithm:
1. Validate the OIDC JWT signature against GitHub's published keys, issuer, expiry, audience, repository ID, repository, Run ID, attempt, SHA, ref, event and workflow claims.
2. Fetch `GET /repos/{owner}/{repo}/actions/runs/{run_id}`; require exact repository ID/name, Run ID, `head_sha`, `run_attempt`, `event`, `head_branch`, and `workflow_id`. Fetch the workflow resource and require its `path` to match an allowlist.
3. Require the Run to be in the permitted state (normally `in_progress`), and reject deleted/re-run/superseded workflows or unapproved refs/events.
4. In one DB transaction, `INSERT ... ON CONFLICT (operation_key) DO NOTHING RETURNING ...`. Exactly one concurrent claimant may create the row. A loser returns HTTP 409 with no lease token.
5. Write the initial event in the same transaction. Commit before returning HTTP 201.

Response:
```json
{
  "status": "CLAIMED",
  "claim_id": "<uuid>",
  "operation_key": "<64-hex>",
  "repository_id": 1488040509,
  "run_id": 123456789,
  "run_attempt": 1,
  "head_sha": "<40-hex>",
  "workflow_id": 468838041,
  "workflow_path": ".github/workflows/search-61-resume-validation.yml",
  "command_sha256": "<64-hex>",
  "config_sha256": "<64-hex>",
  "lease_epoch": 1,
  "lease_expires_at": "2026-12-28T10:00:00Z",
  "lease_token": "<short-lived-signed-token>"
}
```

The current Python client must be upgraded to validate the full response, including repository ID, run attempt, workflow identity, lease expiry and signed lease token. Do not accept a response merely because it says `durability=persistent-atomic`.

### `POST /v1/claims/{claim_id}/renew`

Request: `{ "lease_epoch": 1, "run_id": 123456789, "run_attempt": 1 }`.

Perform one conditional UPDATE:
```sql
UPDATE search61_claims
SET lease_expires_at = now() + interval '90 seconds',
    updated_at = now()
WHERE claim_id = $1
  AND status = 'RUNNING'
  AND lease_epoch = $2
  AND lease_owner = $3
  AND lease_expires_at > now()
RETURNING lease_expires_at;
```

No returned row means the lease was lost: return 409/423 and deny further work. Renewals do not change the epoch; a new owner/resume always increments it.

### `POST /v1/claims/{claim_id}/checkpoint`

Require the current lease epoch. Validate the Artifact by querying GitHub:
- artifact belongs to the exact repository and exact Run;
- artifact is not expired;
- artifact digest and size match the downloaded bytes;
- checkpoint Manifest and event-chain digest validate;
- state is internally consistent and is not a summary-only or Recovery-only representation.

Persist Artifact ID, Run ID, digest, size and Manifest SHA in the same transaction as the checkpoint event.

### `POST /v1/claims/resume`

Require the old claim ID/key and exact checkpoint digest. In one transaction:
1. lock the old claim row with `SELECT ... FOR UPDATE`;
2. require status `INTERRUPTED`, checkpoint verified, and the old Run terminal/cancelled/expired;
3. reject if the checkpoint was already resumed;
4. validate the new Run's OIDC identity and GitHub API metadata;
5. increment `lease_epoch` monotonically and record the new lease owner;
6. create a new claim/event linked by `resumed_from_claim_id`, without deleting or overwriting the old claim.
Only one concurrent resume may win.

### `POST /v1/claims/{claim_id}/complete` and `/interrupt`

Require the current lease epoch, owner, and unexpired lease. A stale epoch always receives 409. A terminal state is immutable except for append-only audit annotations; do not erase or recycle it.

### `GET /v1/claims/{claim_id}`

Read-only state and event journal for operators and audit.

## 5. Fencing and Runner process semantics

A database fencing epoch protects DB writes, but it does not magically stop an already-running child process. The Runner wrapper must:
- start Fastchess only after successful claim acquisition;
- renew at a fraction of the lease TTL (e.g. every 30 seconds for a 90-second lease);
- monitor the renewal response and process group;
- on any timeout, HTTP error, epoch mismatch or lost ownership, stop admitting games and terminate the entire child process group (TERM, bounded grace, then KILL);
- require a successful lease check immediately before each new batch and before publishing checkpoint/terminal state;
- reject all callbacks carrying an old epoch.

The service must never grant a second owner while the old lease remains valid. After expiry, it may issue a higher epoch only after verifying the previous Run is no longer active or explicitly abandoned. The old epoch can never be renewed or complete.

## 6. Mandatory acceptance tests before enabling

1. **100-way initial race:** 100 independent clients/Runner IDs submit the same operation key concurrently; exactly one 201, 99 conflicts, one DB row and one initial event.
2. **Durability:** restart service and database connection pool; the claim and event chain remain present.
3. **No deletion:** runtime DB role cannot DELETE claim rows or events; direct DELETE is rejected; terminal claim remains queryable.
4. **Lease race:** two owners compete after expiry; exactly one gets the next epoch.
5. **Fencing:** old epoch cannot renew, checkpoint, interrupt or complete after a new epoch exists.
6. **Process watchdog:** simulate lease loss while a child is running; prove its process group is terminated and no new batch starts.
7. **Resume race:** two independent Runners submit the same prior claim/checkpoint; exactly one resumes; the old claim is retained.
8. **Checkpoint integrity:** wrong Artifact ID, wrong Run, wrong repository, expired artifact, wrong digest, altered Manifest, missing event, changed state SHA and Recovery-only data all reject.
9. **Identity spoofing:** reject mismatched OIDC subject, repository ID, run ID, attempt, run SHA, workflow ID/path, event/ref, baseline/candidate/Harness SHA.
10. **Failure modes:** DB outage, GitHub API outage, token expiry, replayed OIDC `jti`, stale lease and malformed service response all fail closed.
11. **Cross-runner test:** use two genuinely independent GitHub-hosted Runner VMs, not threads in one process.
12. **Backup/restore:** demonstrate point-in-time recovery and retained non-deletable audit events.

Until all mandatory tests pass against a deployed staging and production backend, set the SEARCH-61 global claim gate to `BLOCKED`. Keep current `false &&` workflow hard-disables in place. Do not deploy secrets or placeholder endpoints.

## 7. Current state in this repository

- `tools/search61_durable_claims.py`: HTTP client only; no server or database.
- `tests/test_search61_durable_claims.py`: mock-store concurrency/resume tests only.
- No endpoint/token is configured and no production service is deployed.
- The current client does not yet enforce the full OIDC/Workflow/lease lifecycle contract above.
- Decision remains **BLOCKED**. The GitHub-ref approach is documented as a possible immutable audit mirror, not a replacement authoritative backend.
