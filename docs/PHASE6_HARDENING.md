# Phase 6 hardening and deployment checks

## Request limits

The API rejects oversized bodies before parsing when Content-Length is available and counts streamed bytes otherwise. CSV files retain the 32 MiB limit. Multipart requests allow 33 MiB including framing, JSON requests allow 256 KiB, and sign-in requests allow 4 KiB. The limits apply to each request. They do not replace network-level rate limiting or capacity planning.

## Local container settings

The API and worker use a non-root user, read-only root filesystems, dropped Linux capabilities and no-new-privileges. Temporary files use bounded tmpfs storage. The API ignores forwarded headers and Compose publishes the port on loopback. PostgreSQL remains writable on its named volume. The bundled database password is for local development only.

## Disposable deployment check

With Docker Desktop running, run `python3 tools/verify_deployment.py` from the project directory. The script resolves the supplied Compose configuration, removes published ports and uses a unique project name, image tag, database and volume. It builds and starts the services, then exercises login, CSRF, role enforcement, synthetic imports, worker processing, review and audit. It removes the isolated resources afterward. It refuses external volumes, external networks and bind mounts.

The smoke command refuses to seed a database unless its name is `reconcilex_deploycheck` and the explicit test flag is set. Use the verification script for normal testing. If cleanup fails, inspect the exact project name reported by Docker before removing resources.

## Remaining scope

The app remains a single-workspace local prototype. It has no tenant isolation, MFA, SSO, production secret manager, external audit store or production migration system. Public hosting needs a separate security review, TLS, operational monitoring, backup and restore exercises, and appropriately scoped database credentials. Do not use real financial data in the local demo.
