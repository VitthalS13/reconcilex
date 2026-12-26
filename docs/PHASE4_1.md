# Phase 4.1 — Grouped orders

## Scope

Opt-in `grouped_v1` supports one-to-many, many-to-one and many-to-many
capture groups within one exact order reference and one configured currency.
It checks distinct source IDs, supported statuses, positive amounts at the
configured precision, per-capture fees and net amounts, timezone-aware
timestamps, and a calendar-day window from the earliest internal payment to
the latest capture. Captures must not precede the latest internal payment.

The output records group members and total amounts. It does not infer
individual allocation edges. A matching total requires independent review
before manual approval. The API requires explicit confirmation and records it
in the audit event. Automatic approval is disabled for the grouped policy.

Refunds within multi-record groups, FX, separate taxes, cross-order matching
and split bank settlements are unsupported. Existing one-to-one refund
handling remains available. No database migration is needed.

## Verification

The automated suite covers legacy benchmark agreement and recovery, grouped
cardinalities, mismatched totals, duplicate IDs, currency, time, status, fees,
tax and manual approval. The grouped policy is disabled for automatic
approval. Run the tests against a dedicated PostgreSQL database on the
target machine before relying on PostgreSQL-specific behavior.
