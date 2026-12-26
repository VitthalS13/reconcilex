# Architecture

## Components

The browser calls a same-origin FastAPI API. PostgreSQL holds immutable source batches, run state, result evidence, decisions and audit events. A separate worker claims queued runs and writes results in chunks. Compose gives this workspace a separate project name and database volume. The UI is served by the API and requires no Node build.

## Import

The importer validates CSV shape and required mappings, stores original columns and normalized fields, and quarantines invalid rows. A SHA-256 fingerprint includes file contents, source kind and mapping. Reimporting the same file and mapping returns the existing batch. Conflicting IDs in one batch are quarantined. Header suggestions are conservative and can be edited.

## Matching and recovery

Runs reference exactly one batch per source and a versioned policy. The worker builds a deterministic plan, hashes it, and commits result chunks with the checkpoint in one transaction. An expired lease can be reclaimed. Token checks prevent an obsolete worker from committing after another worker claims the run. Recovery recomputes the plan and verifies its hash before continuing. Results and exports are available only after completion.

Order checks require a unique internal payment and capture, compatible statuses, equal currencies and amounts, configured fees, and valid refund evidence. Settlement checks compare processor net totals with the bank credit and check the configured time window. The synthetic benchmark policy follows its fixture conventions. Unknown policies and unsupported evidence require review.

The worker currently materializes the plan in memory. It is capped at 100,000 source rows per run. Larger volumes need a streaming or partitioned planner and capacity testing. Leases use system clocks, so hosts must have synchronized time.

## Decisions

An approval updates the result and inserts source allocations in the same transaction. A unique constraint on scope, source kind and external ID prevents reuse within a scope across runs. The order scope allocates internal and processor records. The settlement scope allocates processor and bank records. Concurrent conflicts return HTTP 409. Decisions require a reviewer name and reason, and produce audit events. Rejections do not allocate records.

The local identity model may overblock unrelated providers with identical external IDs. A production identity should include tenant, provider and account. An audit row in this database is not tamper-proof.

## Security boundary

The API is intended for trusted local use and binds to loopback through Compose. Local accounts protect API access, and roles restrict write operations. Session and account records live in PostgreSQL. See [access control](PHASE5_ACCESS_CONTROL.md). Do not expose it publicly or upload real financial data. CSV exports escape formula-like text while preserving numeric negative differences. The application does not initiate payments.

Request bodies are bounded before parsing. The local Compose API and worker run with read-only root filesystems and restricted capabilities. See [hardening and deployment checks](PHASE6_HARDENING.md).
