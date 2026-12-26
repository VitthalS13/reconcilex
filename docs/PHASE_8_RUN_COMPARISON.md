# Phase 8 development · Run comparison

This first advanced slice adds a read-only comparison of two completed runs over the same internal, processor and bank batches. Open **Reconciliation**, then **Compare runs** and enter two run IDs.

The comparison aligns results by scope and work key. It reports added, removed and changed results using outcome, reason, currency, expected amount, received amount, difference and the group-review requirement. Review status is displayed for context and does not count as a policy difference. The summary includes the policy configuration and rules version for both runs.

The endpoint is available to signed-in readers under the existing role model. It never changes approvals, allocations or audit records. Runs with different batches are rejected because matching keys alone do not establish shared source evidence.

The comparison is a development feature. It does not compare every evidence field or infer individual pairings. Large comparisons should be measured on PostgreSQL before release.

## Verification

```bash
python3 tools/build_ui.py --check
node --check web/studio.js
python3 -m unittest tests.test_comparison -v
```

The isolated PostgreSQL suite includes the comparison API check. Run the full suite and deployment checks before promoting this branch.
