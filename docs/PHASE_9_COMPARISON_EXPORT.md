# Phase 9 development · Comparison CSV export

After comparing two completed runs over the same source batches, select **Export CSV** in the results section. The download uses the scope and differences filter from the displayed comparison and includes every matching row, including rows on other pages.

The CSV contains the run IDs, scope, work key, change type and each side's result ID, review status, outcome, reason, currency, amounts and group-review flag. A missing side has empty cells. Text that could be interpreted as a spreadsheet formula is escaped. Numeric amounts remain numeric when valid.

The authenticated endpoint is read-only and uses a streaming database cursor. It validates the run pair and scope before starting the response. Exports omit raw source evidence and do not change approvals or allocations.

## Verification

```bash
python3 tools/build_ui.py --check
node --check web/studio.js
python3 -m unittest tests.test_comparison -v
```

The PostgreSQL regression suite exercises the export through the comparison API check. Large export throughput and browser downloads still need deployment-specific verification.
