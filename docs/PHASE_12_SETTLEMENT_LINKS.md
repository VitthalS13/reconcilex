# Phase 12 development · Explicit settlement links

The **Reconciliation → Settlement links** preview checks a supplied mapping between processor captures and bank credits. A capture can be split across bank credits and a credit can receive amounts from multiple captures.

Import `fixtures/settlement-links/processor.csv` and `bank.csv` as their respective source types. Select the batches, choose USD with two decimal places and paste `links.json` into the links field. The example links total USD 125.00.

Each referenced source ID must occur exactly once in its selected batch. Link pairs must be unique and amounts positive at the selected precision. Linked totals must equal each referenced capture's net and each referenced bank credit. The preview checks currency, supported statuses, capture event type, gross minus fee and absence of separate tax.

The check covers referenced records only. It does not infer links, verify the contractual fee rate or timing, process refunds, handle FX, persist allocations, create reconciliation results or approve anything. Independent evidence is still required. Existing reconciliation policies are unchanged.

The authenticated endpoint is `POST /api/settlement-links/validate`, available to analysts and admins with CSRF protection. It accepts processor and bank batch IDs, currency, minor units and up to 500 explicit links. Invalid input returns an error. A valid request with unbalanced or unsupported source records returns `balanced: false` and issues.

## Verification

```bash
python -m unittest tests.test_settlement_links -v
python tools/verify_fixtures.py
python tools/build_ui.py --check
```

The isolated PostgreSQL suite exercises the same validation API.
