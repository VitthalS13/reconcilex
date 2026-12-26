# Demo guide

Use the local synthetic fixtures only. Keep account names, browser profiles and private data out of screenshots.

## Two-minute walkthrough

1. Start the Studio with Docker Compose, create accounts as described in the README, and open http://127.0.0.1:18001. Sign in as an analyst.
2. In Data imports, import `fixtures/grouped-refunds/internal.csv`, `processor.csv` and `bank.csv` under their corresponding source types.
3. Select those batches in Reconciliation. Choose **Linked refunds · manual review**.
4. Set USD, rate 0.02, fixed fee 0.30, refund fee 0, window 3 days and 2 decimal places. Queue the run.
5. Expand order O1. Show the PARTIAL refund and links R1 → P1, R2 → P2 and R3 → P1. The total refunded is USD 30.00.
6. Expand settlement B1. The expected and received bank credit are USD 67.40.
7. Sign out and sign in as a reviewer. Show the order confirmation dialog. Review the evidence before confirming, then show the audit event in Audit history.

## Screenshot suggestions

Capture the page area with the browser profile and other tabs excluded. On macOS, press Command-Shift-4 and select the relevant page area.

- `01-refund-review.png` — order result with the refund links expanded
- `02-audit-history.png` — the corresponding review event
- `03-data-imports.png` — the synthetic source batches

Save approved synthetic screenshots in `docs/screenshots/` and link them from the README. Inspect each image for private information before publishing. The included screenshots were captured before local sign-in was added, using the synthetic grouped-refunds fixture. See [refund review](screenshots/01-refund-review.png), [audit history](screenshots/02-audit-history.png) and [data imports](screenshots/03-data-imports.png).
