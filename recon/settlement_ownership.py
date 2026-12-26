"""Coordinate settlement ownership across run approvals and the review register."""
from sqlalchemy import delete, insert, select, text, tuple_
from .db import Allocation, SettlementClaim, SettlementOwnership


class OwnershipConflict(Exception):
    """At least one settlement source belongs to another approval."""


def lock(c):
    # All callers have already written in SQLite. PostgreSQL uses one transaction
    # lock to serialize cross-workflow checks, including historical claims.
    if c.dialect.name == "postgresql":
        c.execute(text("SELECT pg_advisory_xact_lock(742135911)"))
    elif c.dialect.name != "sqlite":
        raise ValueError("Unsupported database for settlement ownership.")


def reserve(c, keys, owner_type, owner_id):
    keys = sorted(set((kind, key) for kind, key in keys if kind in ("processor", "bank")))
    if not keys:
        return
    lock(c)
    missing = []
    for start in range(0, len(keys), 200):
        chunk = keys[start:start+200]
        legacy = c.execute(select(Allocation.kind, Allocation.external_id, Allocation.result_id)
            .where(Allocation.scope == "SETTLEMENT",
                   tuple_(Allocation.kind, Allocation.external_id).in_(chunk)))
        if any(owner_type != "result" or row.result_id != owner_id for row in legacy):
            raise OwnershipConflict()
        reviews = c.execute(select(SettlementClaim.kind, SettlementClaim.external_id, SettlementClaim.review_id)
            .where(tuple_(SettlementClaim.kind, SettlementClaim.external_id).in_(chunk)))
        if any(owner_type != "review" or row.review_id != owner_id for row in reviews):
            raise OwnershipConflict()
        owners = c.execute(select(SettlementOwnership.kind, SettlementOwnership.external_id,
            SettlementOwnership.owner_type, SettlementOwnership.owner_id)
            .where(tuple_(SettlementOwnership.kind, SettlementOwnership.external_id).in_(chunk))).all()
        if any((r.owner_type, r.owner_id) != (owner_type, owner_id) for r in owners):
            raise OwnershipConflict()
        present = {(r.kind, r.external_id) for r in owners}
        missing.extend({"kind":kind, "external_id":key, "owner_type":owner_type, "owner_id":owner_id}
                       for kind, key in chunk if (kind, key) not in present)
    for start in range(0, len(missing), 500):
        c.execute(insert(SettlementOwnership), missing[start:start+500])


def release(c, owner_type, owner_id):
    lock(c)
    c.execute(delete(SettlementOwnership).where(SettlementOwnership.owner_type == owner_type,
                                                 SettlementOwnership.owner_id == owner_id))


def historical_overlaps(c, offset=0, limit=50):
    return c.execute(select(SettlementClaim.kind, SettlementClaim.external_id,
        SettlementClaim.review_id, Allocation.result_id)
        .join(Allocation, (Allocation.kind == SettlementClaim.kind) &
              (Allocation.external_id == SettlementClaim.external_id))
        .where(Allocation.scope == "SETTLEMENT")
        .order_by(SettlementClaim.kind, SettlementClaim.external_id)
        .offset(offset).limit(limit)).mappings().all()
