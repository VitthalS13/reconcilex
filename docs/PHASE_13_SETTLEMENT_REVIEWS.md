# Phase 13 · Settlement review register

Reconciliation → Settlement links validates explicit processor-to-bank links. Analysts and admins can submit a balanced mapping with a reason and evidence reference. The submission is stored as an immutable proposal. Reviewers and admins can approve or reject it, and revoke an approval with a reason. A proposer cannot decide their own proposal.

Approval revalidates the mapping and reserves each referenced source ID within the register. Competing approvals cannot reserve the same kind and external ID. Revocation releases those reservations. Decisions use the current version and are recorded in audit history. Submissions use a request key to safely retry the same request.

The register covers only explicitly referenced records. It does not infer links, check contractual fees or timing, post to an external ledger, or change reconciliation runs. Phase 14 adds cross-workflow reservation enforcement for settlement approvals. See [Phase 14](PHASE_14_CROSS_WORKFLOW_CLAIMS.md) for upgrade and historical overlap guidance. Use synthetic data in this local prototype.

The API exposes `POST /api/settlement-reviews`, `GET /api/settlement-reviews`, `GET /api/settlement-reviews/{id}`, and `POST /api/settlement-reviews/{id}/decision`. Decisions require an actor, reason, version and action of approve, reject or revoke. Authentication and CSRF checks apply in required mode.

## Verification

```bash
python3 -m unittest tests.test_settlement_reviews tests.test_auth -v
python3 tools/build_ui.py --check
node --check web/studio.js
```

The PostgreSQL suite also covers concurrent claims and the review lifecycle. New tables are created at startup by the existing schema initialization. Back up the local database before upgrading.
