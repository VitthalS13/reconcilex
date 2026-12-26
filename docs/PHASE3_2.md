# Investigation improvements

- Added read-only source suggestions within the current run, with shared and differing fields.
- Added a draft validation endpoint. Submission still revalidates and requires an assigned investigator and evidence reference.
- The UI now displays validation details, including structured field errors.
- Unsupported processor timestamp changes require corrected source data and a new run.
- Suggestions are heuristics. They can omit candidates and do not establish identity or authorize corrections.
- The upgrade script preserves the running Compose project name and backs up its database before rebuilding.

## Verification

14 Python regression tests passed on SQLite. The exception lifecycle and
similarity/preview checks passed on an isolated PostgreSQL database.
Chromium exercised source suggestions, failed and successful draft checks,
submission and separate review. Existing import and approval browser tests
also passed. The Mac upgrade script was syntax-checked and exercised with
simulated Docker commands. Docker Compose and Safari on the user's Mac
were not available for direct testing.
