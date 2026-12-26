# Phase 15 · Bounded settlement allocation suggestions

The Settlement links screen can generate a read-only draft for an exact
settlement reference across one processor batch and one bank batch. Select the
currency and precision. Each batch may contain at most 40 records for that
reference. Only valid, positive, same-currency settled captures and supported
bank credits are eligible. Separate tax is unsupported.

The solver uses integer minor units and a maximum-flow calculation. It returns
one balanced draft when possible and identifies whether multiple allocations
are feasible. Optional allowed pairs restrict the search using independently
verified links. A unique result is unique only within those constraints.
An infeasible result includes the matched total and no draft.

Copy a draft into the explicit links editor, validate it, and submit through
the existing independent review process if appropriate. Suggestions never
create approvals, reservations or ledger entries. Matching references alone
cannot establish the correct individual links.

## Verification

```bash
python3 -m unittest tests.test_settlement_suggestions -v
python3 tools/build_ui.py --check
node --check web/studio.js
```

The tests compare the solver against exhaustive small examples and exercise
API validation and read-only behavior on SQLite and PostgreSQL. This bounded
prototype does not solve arbitrary large batches or infer links across
different settlement references.
