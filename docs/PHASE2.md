# Phase 2

## Workflow

Cases start open and move through investigating, awaiting approval and resolved. A reviewer can return a proposal for further investigation. Reopening a resolution releases its local allocations and reopens linked cases. The original result and source rows remain immutable.

Order cases allow internal fields and processor order references. Settlement cases allow bank fields and processor settlement references. Shared processor financial fields require a corrected import and a new run until cross-scope revalidation is available.

A proposal overlays allowed field corrections on source rows from the same run. Duplicate exclusion requires a retained source with the same kind and external ID. The engine revalidates the target under the original policy. Every original case row must be accounted for. Approval repeats validation, requires a different entered name, and reserves source allocations transactionally. A version check prevents stale decisions.

Fully covered sibling exceptions in the same run and scope can be linked to the approved resolution. Existing pending proposals are left for explicit review. Link them to a root resolution only when its approved allocations cover every original row. Case events and audit entries record actions and evidence references.

## Data and deployment

The new case and event tables are additive. Startup creates missing tables. The Compose project and volume names are unchanged from v2. Back up before upgrading. This is not a general schema migration system.

## Limits

Review names and evidence references are operator supplied. There is no identity verification, role enforcement, independent document validation or external ledger posting. Revalidation runs against the whole selected batch in memory. FX, tax policies, general many-to-many matching, write-offs and external integrations remain outside this phase.
