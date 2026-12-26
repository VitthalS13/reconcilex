# Verification report

## Passed

| Check | Result |
| --- | --- |
| Failure-recovery fixture | 11,369 of 11,369 keys, outcomes, reason codes and differences match. Zero missing or extra results. |
| Mixed-exceptions fixture | 1,244 of 1,244 keys, outcomes, reason codes and differences match. |
| Worker interruption | Killed after 250 committed results. Restart completed on attempt 2 with exact benchmark results. Tested with SQLite and PostgreSQL 16.2. |
| Concurrent approval | Two results sharing a processor record were approved concurrently. One returned 200 and one returned 409. Tested with SQLite and PostgreSQL 16.2. |
| Isolation | Distinct batches can reuse source IDs without overwriting one another. Repeated imports and run requests are idempotent. |
| Browser | Chromium smoke test covered CSV inspection/import, policy selection, queueing, results and approval. Desktop results and 390px overview width checked. |
| Export and audit | CSV output, decision conflicts and audit events checked. |
| HTTP loader | Both scenarios passed against a running API and worker backed by PostgreSQL 16.2. Repeated loading reused the same run in SQLite. |
| Fixture integrity | SHA-256 and row counts verified for all eight CSVs. |

## Test environment

Python 3.12 on Linux, PostgreSQL 16.2, SQLite, Chromium and Node for the JavaScript smoke check. Tests were run in a clean Python environment using the pinned dependencies. The Python test suite uses temporary SQLite databases by default. Optional PostgreSQL exercises require explicitly named empty `reconcilex_test_*` databases and leave their test tables in place.

## Limits

Docker was unavailable in the verification environment. The Compose build and Apple Silicon deployment still need a local run. The PostgreSQL server was tested directly, outside Docker. The benchmark checks compare against synthetic expected results. They do not measure production precision, recall, throughput under sustained load, security or regulatory compliance.
