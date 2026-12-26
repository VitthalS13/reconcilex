# ReconcileX Studio

A local financial reconciliation workspace for importing internal payments, processor events and bank settlements, investigating exceptions and reviewing evidence-backed matches.

## Features

- CSV inspection, editable column mapping, immutable source records and invalid-row quarantine
- Deterministic order and settlement rules with configurable currency, fees and timing
- Grouped orders and explicitly linked refunds with manual confirmation
- Exception investigation, proposals, independent review and audit history
- Opt-in automatic approval for eligible exact matches, with allocation conflict protection
- Background processing, checkpoints, recovery and CSV export
- Read-only comparison of runs over the same batches, with CSV export
- Policy impact summaries and configurable release checks for matched and removed results
- Read-only validation of explicitly supplied many-to-many settlement links
- Independently reviewed settlement links with cross-workflow allocation protection
- Bounded settlement allocation drafts with ambiguity detection
- Local accounts, role-based access, session protection and audit logging
- PostgreSQL and Docker Compose, with isolated regression checks

## Dashboard preview

The synthetic linked-refund example shows explicit refund-to-capture links and the independently matched bank settlement. These screenshots predate the local sign-in screen.

<img src="docs/screenshots/01-refund-review.png" alt="Linked refund review and settlement results" width="900">

[Audit history](docs/screenshots/02-audit-history.png) · [Data imports](docs/screenshots/03-data-imports.png)

## Architecture

```mermaid
flowchart TD
    UI["Studio dashboard"] --> API["FastAPI"]
    API <--> DB[("PostgreSQL")]
    Worker["Background worker"] <--> DB
    Worker --> Rules["Deterministic rules"]
```

The API stores source batches and queues runs. The worker claims runs, evaluates rules and checkpoints results. Review decisions and allocations are recorded in PostgreSQL. The dashboard is served by the API. See [architecture details](docs/ARCHITECTURE.md).

## Verification snapshot

The approval-dialog update is documented in [2.7.1 verification](docs/VERIFICATION_2_7_1.md). Earlier hardening and Mac checks are in [2.7.0 verification](docs/VERIFICATION_2_7.md). Earlier access-control checks are in [Phase 5 notes](docs/VERIFICATION_2_6.md). Earlier Phase 4.2 checks covered linked refunds, concurrent allocation protection and recovery. The synthetic benchmark matched 11,369 of 11,369 expected outcomes, reasons and differences. The full automatic-approval check approved 10,813 eligible results and left 556 exceptions for review. See [Phase 4.2 notes](docs/VERIFICATION_2_5.md).

Check the [Verify Studio workflow](https://github.com/VitthalS13/reconcilex-studio/actions/workflows/verify.yml) for the current revision. It runs fixture, UI, Python, PostgreSQL and isolated Docker deployment checks.

## Start locally

Install Docker Desktop and start it. From the extracted project directory, run

```bash
docker compose up --build -d
curl -fsS http://127.0.0.1:18001/api/health
```

Create local accounts from the same project directory before signing in. Each command prompts for a password of 12–128 characters. Use distinct accounts for independent review.

```bash
docker compose exec api python -m recon.auth_cli create-user admin --role admin
docker compose exec api python -m recon.auth_cli create-user analyst --role analyst
docker compose exec api python -m recon.auth_cli create-user reviewer --role reviewer
open http://127.0.0.1:18001
```

Viewers can read. Analysts can import, run and propose. Reviewers can approve and return. Admins have both sets of permissions. A proposer cannot approve their own case. See [access control](docs/PHASE5_ACCESS_CONTROL.md) for account management.

The UI is bound to the local machine on port 18001. If you already have a Studio instance on that port, use the upgrade procedure below.

## Upgrade an existing Mac installation

Keep the existing Compose project running. From this extracted directory run

```bash
bash tools/upgrade_macos.sh
```

The script identifies the running Studio project, dumps its PostgreSQL database to Downloads, rebuilds the same project and checks version 2.7.1. Create accounts using the commands above after upgrading. Use the same Compose project name shown by the script if it differs from the directory default. Keep the backup and previous release. Do not use `docker compose down -v` to preserve data.

## Try linked refunds

1. In Data imports, import the three CSVs in `fixtures/grouped-refunds` as internal, processor and bank respectively.
2. Check that the processor column `original_capture_id` maps to `capture_reference`.
3. In Reconciliation select those batches and **Linked refunds · manual review**.
4. Set USD, rate 0.02, fixed fee 0.30, fixed fee per refund 0, window 3 days and 2 decimal places.
5. Queue the run. Order O1 has USD 100.00 captured and USD 30.00 refunded. Settlement B1 is USD 67.40.
6. Inspect the refund links and approve the order only after checking independent evidence and confirming the group. Automatic approval is unavailable for this policy.

The example is synthetic. See `docs/PHASE4_2.md` for assumptions and limitations.

Approval errors appear inside the review dialog. A previously allocated source ID can block another approval even when the displayed amounts match. Use fresh synthetic IDs for a separate test scenario, or review the existing allocation. Keep real source IDs unchanged.

## Compare policies

In Reconciliation, open **Compare runs** and enter two completed run IDs using the same three source batches. The left run is the baseline and the right run is the candidate. Review the outcome transitions and export the comparison as CSV.

The policy release check evaluates maximum counts of no-longer-matched and removed results per scope. It does not evaluate every risk or approve results. See [run comparison](docs/PHASE_8_RUN_COMPARISON.md), [CSV export](docs/PHASE_9_COMPARISON_EXPORT.md), [policy impact](docs/PHASE_10_POLICY_IMPACT.md) and [release checks](docs/PHASE_11_POLICY_GATE.md).

## Validate settlement links

In Reconciliation, open **Settlement links**. Import the processor and bank CSVs from `fixtures/settlement-links`, select the resulting batches, and paste the contents of `links.json`. Use USD and two decimal places.

This preview checks conservation for the referenced records. It does not infer links, reconcile a full batch or approve a payment. See [Phase 12](docs/PHASE_12_SETTLEMENT_LINKS.md) for limitations.

### Settlement review register

After validating explicit links, an analyst can submit a balanced mapping for independent review. A reviewer can approve or reject it and revoke an approval with a reason. The register records decisions and prevents overlapping approved source IDs. [Phase 14](docs/PHASE_14_CROSS_WORKFLOW_CLAIMS.md) extends protection across settlement reviews and reconciliation approvals. See [Phase 13](docs/PHASE_13_SETTLEMENT_REVIEWS.md) for scope and verification.

### Settlement allocation suggestions

[Phase 15](docs/PHASE_15_SETTLEMENT_SUGGESTIONS.md) adds bounded, read-only allocation drafts with ambiguity detection and optional allowed pairs. Every draft still requires independent validation and review.

## Verify

```bash
python3 tools/verify_fixtures.py
python3 tools/build_ui.py --check
node --check web/studio.js
python3 -m pip install -r requirements.txt -r requirements-dev.txt
python3 -m unittest discover -s tests -p 'test_*.py' -v
```

Use a virtual environment for local Python dependencies. The suite uses temporary SQLite databases by default. On the upgraded Mac, run `bash tools/check_postgres_macos.sh` from the extracted project directory. It uses the local API container and creates isolated test databases. Alternatively, set `RECON_TEST_ADMIN_URL` to a URL for the **postgres** administrative database on a disposable test server and run `python3 tools/check_postgres.py`. This creates and drops only uniquely named test databases. The role needs permission to create databases. Never use a production server for tests.

The GitHub Actions workflow runs the suite, PostgreSQL checks and an isolated Compose deployment smoke test on pushes and pull requests.

To run the deployment check locally with Docker Desktop running

```bash
python3 tools/verify_deployment.py
```

This creates and removes a uniquely named test project and its test volume. It does not publish a port or use the Studio database volume.

## Scope and safety

This is a single-workspace local portfolio prototype. Local accounts and role checks protect API access. There is no tenant isolation, SSO or MFA. Keep it on localhost and use synthetic data. The Compose password is for local development only. Refund links must be explicit and within the same order. FX, separate taxes and inferred individual payment pairings are outside this release. Split bank deposits can be recorded in the separate explicit-link review register. A bank settlement can match independently while the order remains under investigation.

## Data attribution

The `mixed-exceptions` and `failure-recovery` CSVs are unchanged copies of [ReconRiver synthetic reconciliation dataset](https://huggingface.co/datasets/heybadrinath/reconriver-synthetic-reconciliation) by heybadrinath, licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The source notes and manifest record attribution and checksums. The grouped examples are local synthetic fixtures. Verify rights for any additional datasets before publishing.

## License

The [MIT License](LICENSE) applies to original ReconcileX Studio project code and documentation. It does not replace or change third-party dataset licenses, attribution requirements, or dependency licenses. In particular, the ReconRiver CSVs retain their CC BY 4.0 terms and attribution above.

## Release checklist

Run `python3 tools/release_audit.py` in a full Git checkout to screen tracked files and reachable history for selected credential patterns and sensitive filenames. This screening cannot certify that a repository is safe to publish. Review datasets, screenshots, binary files, history and licensing manually. See [the private portfolio release readiness checklist](docs/RELEASE_READINESS.md).

See [the release checklist](docs/GITHUB_RELEASE.md) for publishing steps and [the demo guide](docs/DEMO.md) for screenshots. Historical phase notes are in `docs/`.
