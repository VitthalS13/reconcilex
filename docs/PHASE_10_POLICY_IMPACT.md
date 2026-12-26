# Phase 10 development · Policy impact reporting

Run a comparison from **Reconciliation → Compare runs** to see outcome counts by scope and the transitions between outcomes. The left run is the baseline and the right run is the candidate.

The report separates added and removed results from results present in both runs. For shared results, it counts newly matched, no longer matched, still matched and still unmatched outcomes. MATCHED and REFUND_MATCHED are treated as matched outcomes. A matched outcome can still require manual review.

Counts cover the full selected scope regardless of pagination or the differences-only display setting. Outcome transitions omit unchanged outcomes, including rows with only amount, reason or review-status differences. Amount and reason details remain available in the comparison and CSV export.

The report is read-only. It does not approve results, change allocations or establish that a policy change is safe. Order and settlement counts are shown separately to avoid treating them as a single financial total.

## Verification

```bash
python3 tools/build_ui.py --check
node --check web/studio.js
python3 -m unittest tests.test_comparison -v
```

The comparison API check also runs in the isolated PostgreSQL suite.
