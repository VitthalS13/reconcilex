# Version 2.5.0 verification

## Local Mac verification

The development Mac reported all nine isolated PostgreSQL checks passing.

| Check | Result |
|---|---|
| Grouped orders | Pass |
| Linked refunds | Pass |
| Automatic approval | Pass |
| Exception cases | Pass |
| Batch isolation | Pass |
| Source browser | Pass |
| Approval recovery | Pass |
| Worker recovery | Pass |
| Full automatic approval | Pass |

The recovery test stopped a worker at checkpoint 250 and resumed on attempt 2. The synthetic benchmark matched 11,369 of 11,369 outcomes, reason codes and differences. The full approval test left 556 exceptions for review after approving 10,813 eligible results.

A dashboard screenshot from the development Mac showed order O1 as REFUND_MATCHED with a PARTIAL refund and settlement B1 as MATCHED for USD 67.40. Both were pending review at the time of the screenshot.

The test output also contained a Starlette test-client deprecation warning about httpx. The checks passed despite the warning. Track the dependency update separately and rerun tests when changing it.

## Release gates

- The initial [GitHub Actions verification](https://github.com/VitthalS13/reconcilex-studio/actions/runs/51766460989) passed, including PostgreSQL and Docker checks.
- Clean synthetic dashboard screenshots are included in [screenshots](screenshots/).
- Both benchmark scenarios match the upstream ReconRiver dataset files by Git blob ID. The dataset is published under CC BY 4.0. See the fixture source notes.

These checks cover the included fixtures and workflows. They do not establish production readiness or validate real provider contracts.
