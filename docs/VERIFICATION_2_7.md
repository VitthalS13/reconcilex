# ReconcileX Studio 2.7.0 verification

## Results

| Check | Result |
| --- | --- |
| Python regression suite | 30 tests passed |
| PostgreSQL 16.16 | All nine isolated checks passed |
| Synthetic recovery benchmark | 11,369 of 11,369 outcomes, reasons and differences matched |
| Automatic approval | 10,813 approved, 556 exceptions retained |
| Browser workflows | Authentication, import, review, cases and automatic approval passed |
| Request limits | Declared and streamed oversized requests rejected |
| Deployment smoke workflow | Passed against a local API, worker and PostgreSQL 16.16 |
| Fixtures and UI | Checksums, row counts, bundle consistency and JavaScript syntax passed |
| Python dependencies | pip check passed |
| Docker Compose deployment | Passed on the user's Mac in an isolated Compose project |
| Mac manual review | Run #15 showed two approved results and two `result_approved` events by the reviewer |

The development environment exercised the smoke workflow using local processes. The user subsequently reported `PASS isolated Compose deployment verification` on macOS, including API, worker, authentication, role controls, import, review and audit. The isolated test resources were removed afterward. The manual linked-refund check used fresh synthetic IDs because an earlier test had already allocated the original IDs. Run #15 showed zero pending results, two approvals and zero exceptions. The screenshots showed two approval events by the reviewer. The GitHub Actions workflow includes the isolated Compose check, but this revision has not been verified on GitHub.

## Reproduce

```bash
python3 -m pip install -r requirements.txt -r requirements-dev.txt
python3 tools/verify_fixtures.py
python3 tools/build_ui.py --check
node --check web/studio.js
python3 -m unittest discover -s tests -p 'test_*.py' -v
```

With Docker Desktop running, execute `python3 tools/verify_deployment.py` from the project directory. It creates a uniquely named test project with no published ports and removes its test resources afterward. The existing Studio database is not used.

The PostgreSQL checks for an installed Studio are available through `bash tools/check_postgres_macos.sh`. Browser tests require Playwright and Chromium. Run `python3 -m tests.browser_auth` for the authenticated workflow.

The Starlette test client emits an upstream HTTP client deprecation warning during tests. The checks passed with that warning.
