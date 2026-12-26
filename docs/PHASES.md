# Reconstruction phases

| Phase | Work | Verification |
| --- | --- | --- |
| 1. Baseline | Reviewed supplied source and scenario files. Identified the 10,000-row import cap, shared source IDs and incorrect invalid-timestamp reason handling. | Baseline direct rule run produced 11,369 outcomes, with 50 reason mismatches. |
| 2. Import | Separate immutable batches, source-aware header suggestions, editable mapping, raw-row retention, row quarantine and duplicate detection. | Full-size imports, conflicting IDs, oversized identifiers and repeated uploads checked. |
| 3. Reconciliation | Explicit strict, synthetic and custom policies, deterministic rules, evidence and scoped runs. | Exact outcome, reason and difference comparison against both bundled scenarios. |
| 4. Recovery | Separate worker, leased claims, fenced chunk commits and deterministic plan verification. | Worker killed at checkpoint 250 and resumed on attempt 2 against SQLite and PostgreSQL 16.2. |
| 5. Review | Transactional decisions, per-scope allocation uniqueness, audit trail, filters and CSV export. | Concurrent approvals sharing a processor record yield one success and one conflict. Export and idempotency checks passed. |
| 6. Workspace | Browser pages for overview, imports, runs, exceptions, evidence review and audit. | Chromium exercised import, policy selection, run creation and review. Desktop and narrow viewport checked. |
| 7. Delivery | Independent Compose services and volume, fixtures, checksum verifier and repeatable loader. | Live HTTP loader tested with PostgreSQL and SQLite. Docker Compose execution requires Docker on the target machine. |

## Remaining production work

This is a local prototype. A production release needs a threat model, authenticated identities, authorization and tenant boundaries, secrets management, migrations and tested backups, observability and operational ownership. Validate settlement policies against actual contracts and independently labelled data. Add FX, tax, partial and many-to-many settlement models and provider adapters as requirements warrant. Load-test sustained traffic and failure modes with realistic data. No claim of production readiness is made.
