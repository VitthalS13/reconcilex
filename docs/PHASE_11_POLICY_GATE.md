# Phase 11 development · Policy release check

Compare two completed runs over the same source batches. The left run is the baseline and the right run is the candidate. In **Reconciliation → Compare runs**, use **Policy release check** to set the maximum number of no-longer-matched and removed results per scope.

The check passes only when every populated scope is within both limits. An empty comparison fails. A result can pass the check while having other issues, including newly added exceptions, changed amounts or manual review requirements. Review the impact report and evidence before deciding whether to release a policy.

The authenticated GET endpoint is `/api/run-comparisons/gate` and requires `left`, `right`, `max_no_longer_matched` and `max_removed`. An optional `scope` is ORDER or SETTLEMENT. The response contains the limits, individual checks and the overall result. Invalid run pairs return an error.

For a local deployment, the read-only CLI uses the configured `DATABASE_URL`. Run it from the application container or an environment with the same database configuration. For example, with existing run IDs 1 and 2

```bash
python -m tools.policy_gate --left 1 --right 2 --max-no-longer-matched 0 --max-removed 0
```

Exit code 0 means the limits passed, 1 means the limits failed or there were no results, and 2 means invalid arguments, an invalid run pair or a database error. The CLI prints a JSON report when evaluation succeeds. No approvals, allocations or policy settings are changed.

## Verification

```bash
python tools/build_ui.py --check
node --check web/studio.js
python -m unittest tests.test_comparison -v
```

The isolated PostgreSQL suite also exercises the gate API and CLI.
