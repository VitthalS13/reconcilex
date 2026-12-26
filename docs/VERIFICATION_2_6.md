# ReconcileX Studio 2.6.0 verification

## Local checks

| Check | Result |
| --- | --- |
| Python regression suite | Passed on SQLite |
| PostgreSQL 16.16 | All nine isolated checks passed |
| Required authentication | Passed role, CSRF, identity, independent case review, revocation and throttling checks |
| Browser authentication | Passed sign-in, invalid password, session reload, role controls, import, review, sign-out and audit |
| Browser regression | Passed import, case investigation, and automatic approval workflows in explicit development bypass mode |
| Fixtures and UI bundle | Checksums, row counts, bundle consistency and JavaScript syntax passed |
| Recovery benchmark | 11,369 of 11,369 outcomes, reasons and differences matched |
| Full automatic approval | 10,813 approved and 556 exceptions retained |

PostgreSQL checks ran against a disposable local PostgreSQL 16.16 server. Browser checks used headless Chromium with a local API and worker. The Docker image build and GitHub Actions for this release still require a Docker-capable environment and a push, respectively.

## Reproduce

```bash
python3 -m pip install -r requirements.txt -r requirements-dev.txt
python3 tools/verify_fixtures.py
python3 tools/build_ui.py --check
node --check web/studio.js
python3 -m unittest discover -s tests -p 'test_*.py' -v
```

For isolated PostgreSQL checks, start the local Compose installation and run `bash tools/check_postgres_macos.sh`. For browser checks, install Playwright and Chromium, then run `python3 -m tests.browser_auth`. Set `CHROMIUM_PATH` if using an existing Chromium executable.

The Starlette test client emits an upstream HTTP client deprecation warning during tests. The checks passed with that warning.
