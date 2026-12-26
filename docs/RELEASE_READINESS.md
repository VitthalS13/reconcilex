# Private portfolio release review

## Scope

ReconcileX Studio is a localhost portfolio prototype using synthetic data. The Phase 8–11 features cover read-only run comparison, CSV export, policy impact and configurable policy release checks. A passing release check covers only its configured limits. It does not authorize financial decisions.

## Verification

Run the Verify Studio workflow on the exact commit proposed for release. It checks fixture integrity, the generated dashboard, JavaScript syntax, Python tests, isolated PostgreSQL tests and a disposable Compose deployment. The deployment check uses its own database volume.

Review the README setup steps with a clean local installation. Check the sign-in flow and use separate analyst and reviewer accounts for independent review. Keep a database backup before upgrading an existing installation.

## Before any public release

- Review the repository and its entire Git history for secrets, private data and screenshots. A clean current tree alone does not cover history.
- Confirm attribution and redistribution terms for all data and assets. The bundled ReconRiver scenarios are attributed in the README and source notes.
- The MIT License in `LICENSE` covers original project code and documentation. Third-party data and assets remain subject to their own licenses and attribution requirements.
- Review the demonstration screenshots. The included images predate sign-in and show synthetic data.
- Keep the repository private until the owner explicitly approves publication.

## Deployment boundary

The application is designed for local use. Public or multi-tenant deployment requires additional security and operational work, including identity management, tenant isolation, secret management, migrations, tested restore procedures, monitoring and independent security review.
