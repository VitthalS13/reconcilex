# Phase 14 · Cross-workflow settlement protection

Settlement review approvals and reconciliation result approvals now share ownership
of processor and bank source IDs in the SETTLEMENT scope. A source cannot be
approved by both workflows, including when requests arrive concurrently. ORDER
allocations remain a separate scope because the same processor record can
participate in both an order and its settlement.

Manual decisions, case resolutions, and automatic approvals check ownership.
Automatic approval previews show existing conflicts and workers skip sources
already claimed. Revoking a register approval or reopening a resolved case
releases its ownership within the same transaction.

## Existing installations

The application creates the new ownership table at startup. Existing allocations
and register claims are checked without a bulk backfill. The settlement review
list reports historical overlaps, also available through
`GET /api/settlement-reviews/overlaps` with offset and limit parameters.
Investigate each overlap and revoke the register approval when appropriate.
Previously approved results are not silently modified.

Back up the database and stop all older API and worker processes before
upgrading. Run the API and workers at the same version so every writer uses the
ownership checks. PostgreSQL serializes cross-workflow claims with a transaction
advisory lock. SQLite uses its writer transaction lock. The lock is deliberately
coarse and may limit throughput under high approval concurrency.

This is local application protection. It does not post to a bank or ledger,
resolve historical overlaps automatically, or infer settlement links.

## Verification

```bash
python3 -m unittest tests.test_cross_workflow -v
python3 tools/build_ui.py --check
node --check web/studio.js
```

The PostgreSQL suite also exercises the cross-workflow checks. Tests cover
approval in either order, concurrent claims, automatic skips, release on
revocation, and detection of historical overlaps.
