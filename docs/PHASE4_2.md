# Phase 4.2 · Linked refunds

Version 2.5.0 adds the opt-in `refunds_v1` policy without a database schema migration.

## Rules

- Each refund is a negative processor event with a `capture_reference` matching a capture's source ID in the same order.
- Internal and capture gross totals must match. Captures use the configured percentage plus fixed fee, rounded to currency precision.
- Each refund uses the configured fixed refund fee. Net equals signed gross minus fee. Refunds cannot precede their capture or exceed its gross in aggregate.
- One currency, supported statuses, timezone-aware timestamps and no separate tax are required. The capture window follows the grouped-order policy.
- A verified refund group reports PARTIAL or FULL. It does not infer individual internal-payment-to-capture pairings. Manual confirmation is required, and automatic approval is disabled.
- Settlement matching independently checks processor net against the bank credit and booking window. A matched settlement does not establish a valid refund link.

Missing links, conflicting IDs and invalid evidence stay in the investigation queue. Import corrected source data and create a new run when the necessary processor fields cannot be edited safely in a case. Multiple internal rows with refund-specific statuses require separate evidence and remain unverified.

## Example

The sample captures are 60 and 40 USD. Refunds of 10 and 5 USD reference P1, and 15 USD references P2. Fees total 2.60 USD, leaving 67.40 USD for the bank. The example's refund fee is zero.

## Verification

The local Python 3.12 suite and the full synthetic benchmark passed using SQLite. The benchmark checked 11,369 outcomes, reasons and differences. JavaScript syntax, the generated bundle and the upgrade script syntax were checked. Docker, live browser interaction and PostgreSQL were unavailable in the build environment. Run the target-machine checks before declaring this release fully verified.
