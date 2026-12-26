# Phase 3 verification

| Check | Result |
| --- | --- |
| Python regression suite | 10 tests passed on isolated SQLite. |
| Full uploaded failure-recovery scenario | 11,369 of 11,369 outcome, reason and difference values matched the supplied expected CSV. |
| Automatic approval | 10,813 pending results became approved. 556 exceptions remained for review. |
| PostgreSQL | The full scenario, competing allocation checks and interrupted approval recovery passed on a temporary PostgreSQL instance. |
| Upgrade | Phase 2 PostgreSQL schema with a seeded batch retained the batch after Phase 3 table creation. |
| Recovery | Worker killed after a 250-result checkpoint resumed on attempt 2 without duplicate approvals. |
| Browser | Chromium exercised import, run review, exception correction and approval, existing-run automatic approval, new-run opt-in and duplicate allocation blocking. |
| Assets | JavaScript syntax and route smoke checks passed. |

The full scenario was tested on isolated databases. Counts assume a fresh database with no earlier allocations. These checks compare the supplied synthetic labels and do not establish accuracy for independent real transactions. Docker Compose and Apple Silicon deployment could not be executed in the verification environment. No production security, load or financial correctness certification is implied.

## Dashboard fix 2.2.1

The dashboard now loads one generated script containing the case, automatic approval and main application functions. The build verifies the bundle matches its sources. Browser smoke tests exercised existing-run approval, new-run opt-in, imports and exception investigation with the bundled script. Safari on macOS and Docker Compose were not available for direct verification.
