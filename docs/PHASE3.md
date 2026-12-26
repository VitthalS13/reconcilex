# Phase 3 automatic approval

## Decision boundary

Automatic approval requires explicit authorization on a new run or on a completed run. The latter records a named operator and reason. A configured policy and matching rules version are required. Only allowlisted exact order matches, full refund links and exact settlement matches with zero difference, no issues and valid source identities qualify.

A planning pass blocks every competing pending claim in the same run. The worker checks current source identities and reserves allocations with database uniqueness constraints. Concurrent requests can leave a result skipped if another run already owns the source. Order and settlement allocations have separate scopes. Provider and tenant namespacing is still needed for production.

## Recovery and audit

Jobs and per-result decisions are stored in additive tables. A leased worker commits result changes, allocations, audit records and a checkpoint in the same transaction. Lease tokens fence stale workers. A restart resumes from the committed ordinal. Failed jobs can be retried. Repeated approval requests return the existing job.

The job retains the requesting operator, reason and policy version. Each automatically approved result has an audit entry. Skipped reasons are paginated in the UI and API. Names are self-asserted and audit records can be changed by a database administrator.

## APIs

- `GET /api/runs/{id}/auto-approval/preview` returns advisory counts.
- `POST /api/runs/{id}/auto-approval` accepts `actor`, `reason` and `confirm: true`.
- `GET /api/runs/{id}/auto-approval` returns the job or null.
- `GET /api/auto-approval-jobs/{id}/items?status=skipped` lists paginated decisions. Use `status=approved` for approvals.
- `POST /api/auto-approval-jobs/{id}/retry` requeues a failed job.
- New run requests accept `auto_approve: true`, `auto_actor` and `confirm_auto_approval: true`. The job starts after reconciliation completes.

## Limits

The preview is advisory and current allocations are checked again at execution. A run with an existing job cannot start another job. Manual case review is still required for exceptions. Correcting shared financial fields requires a corrected import and new run. The application does not post financial entries or verify external documents. In-memory planning limits scale. See the earlier architecture and Phase 2 documents for remaining gaps.
