"""Persist and independently review explicit settlement link mappings."""
import hashlib
import json
import time
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import delete, insert, select, update
from sqlalchemy.exc import IntegrityError

from .auth import identity
from .cases import actor_name, reason_text
from .db import engine, SettlementReview, SettlementClaim, Audit, audit
from .settlement_links import SettlementLinkRequest, validate_links
from .settlement_ownership import reserve, release, historical_overlaps, OwnershipConflict

router = APIRouter(prefix="/api/settlement-reviews", tags=["settlement reviews"])


class Submission(BaseModel):
    actor: str = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=1, max_length=2000)
    request_key: str = Field(min_length=8, max_length=100)
    mapping: SettlementLinkRequest


class Decision(BaseModel):
    actor: str = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=1, max_length=2000)
    version: int = Field(ge=0)
    action: Literal["approve", "reject", "revoke"]


def write_lock(c):
    # SQLite has no SELECT FOR UPDATE. Acquire its writer lock before reading.
    if c.dialect.name == "sqlite":
        c.exec_driver_sql("BEGIN IMMEDIATE")


def review_row(c, rid, lock=False):
    query = select(SettlementReview.__table__).where(SettlementReview.id == rid)
    row = c.execute(query.with_for_update() if lock else query).mappings().first()
    if not row:
        raise HTTPException(404, "Settlement review not found.")
    return dict(row)


def public(row):
    return {k:v for k,v in row.items() if k not in ("digest", "request_key")}


def existing(c, actor, key):
    return c.execute(select(SettlementReview.__table__).where(
        SettlementReview.proposer == actor, SettlementReview.request_key == key)).mappings().first()


def repeat(row, digest):
    if row["digest"] != digest:
        raise HTTPException(409, "Request key was already used for a different proposal.")
    return public(dict(row))


@router.post("")
def submit(body: Submission):
    actor, reason = identity(actor_name(body.actor)), reason_text(body.reason)
    mapping = body.mapping.model_dump(mode="json")
    digest = hashlib.sha256(json.dumps([reason, mapping], sort_keys=True,
        separators=(",", ":")).encode()).hexdigest()
    try:
        with engine.begin() as c:
            write_lock(c)
            old = existing(c, actor, body.request_key)
            if old:
                return repeat(old, digest)
            validation = validate_links(c, body.mapping)
            if not validation["balanced"]:
                raise HTTPException(422, {"message": "Only balanced links can be submitted.",
                                          "issues": validation["issues"]})
            now = time.time()
            rid = c.scalar(insert(SettlementReview).values(proposer=actor, request_key=body.request_key,
                digest=digest, reason=reason, mapping=mapping, validation=validation,
                state="pending", version=0, created=now, updated=now).returning(SettlementReview.id))
            audit(c, "settlement_links_proposed", rid, actor, {"reason":reason})
            return public(review_row(c, rid))
    except IntegrityError as exc:
        # Concurrent submissions with the same key can race on PostgreSQL.
        with engine.connect() as c:
            old = existing(c, actor, body.request_key)
            if old:
                return repeat(old, digest)
        raise HTTPException(409, "Proposal could not be saved. Retry with the same request key.") from exc


@router.get("")
def list_reviews(offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200)):
    with engine.connect() as c:
        rows = c.execute(select(SettlementReview.id, SettlementReview.proposer, SettlementReview.state,
            SettlementReview.version, SettlementReview.mapping, SettlementReview.validation,
            SettlementReview.created).order_by(SettlementReview.id.desc()).offset(offset).limit(limit)).mappings()
        return [{"id":r["id"], "proposer":r["proposer"], "state":r["state"], "version":r["version"],
                 "created":r["created"], "currency":r["mapping"]["currency"],
                 "linked_total":r["validation"]["linked_total"]} for r in rows]


@router.get("/overlaps")
def overlaps(offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200)):
    with engine.connect() as c:
        return [dict(r) for r in historical_overlaps(c, offset, limit)]


@router.get("/{rid}")
def detail(rid: int):
    with engine.connect() as c:
        row = public(review_row(c, rid))
        events = c.execute(select(Audit.event, Audit.actor, Audit.detail, Audit.created).where(
            Audit.subject == str(rid), Audit.event.in_(("settlement_links_proposed",
                "settlement_links_approved", "settlement_links_rejected", "settlement_links_revoked")))
            .order_by(Audit.id)).mappings()
        row["history"] = [dict(e) for e in events]
        return row


@router.post("/{rid}/decision")
def decide(rid: int, body: Decision):
    actor, reason = identity(actor_name(body.actor)), reason_text(body.reason)
    try:
        with engine.begin() as c:
            write_lock(c)
            row = review_row(c, rid, lock=True)
            expected = "approved" if body.action == "revoke" else "pending"
            if row["version"] != body.version or row["state"] != expected:
                raise HTTPException(409, "Settlement review changed. Refresh before deciding.")
            if actor.casefold() == row["proposer"].casefold():
                raise HTTPException(409, "A different reviewer must decide this proposal.")
            if body.action == "approve":
                mapping = SettlementLinkRequest.model_validate(row["mapping"])
                validation = validate_links(c, mapping)
                if not validation["balanced"] or validation != row["validation"]:
                    raise HTTPException(409, "Settlement validation changed. Submit a new proposal.")
                claims = sorted((r["kind"], r["id"]) for r in validation["records"])
                reserve(c, claims, "review", rid)
                c.execute(insert(SettlementClaim), [{"kind":kind, "external_id":key, "review_id":rid}
                    for kind, key in claims])
            elif body.action == "revoke":
                release(c, "review", rid)
                c.execute(delete(SettlementClaim).where(SettlementClaim.review_id == rid))
            state = {"approve":"approved", "reject":"rejected", "revoke":"revoked"}[body.action]
            changed = c.execute(update(SettlementReview).where(SettlementReview.id == rid,
                SettlementReview.version == body.version, SettlementReview.state == expected)
                .values(state=state, version=body.version+1, updated=time.time())).rowcount
            if changed != 1:
                raise HTTPException(409, "Settlement review changed. Refresh before deciding.")
            audit(c, "settlement_links_" + state, rid, actor, {"reason":reason, "version":body.version+1})
            return public(review_row(c, rid))
    except (IntegrityError, OwnershipConflict) as exc:
        raise HTTPException(409, "A source ID is already claimed by a settlement review or reconciliation result.") from exc
