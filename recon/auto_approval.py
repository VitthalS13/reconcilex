"""Opt-in, durable approval of strictly verified matches. Exceptions never enter this path."""
import os
import sys
import time
import uuid
from collections import Counter
from decimal import Decimal, InvalidOperation
from typing import Literal
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select, insert, update, delete, tuple_, or_, func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import OperationalError
from .auth import identity
from .settlement_ownership import reserve as reserve_settlement, release as release_settlement, OwnershipConflict
from .rules import RULES_VERSION
from .db import (engine, AutoJob, AutoItem, Run, Result, Allocation, SourceRow, Batch, Audit, audit,
                 SettlementClaim, SettlementOwnership)

router = APIRouter(tags=["automatic approval"])
POLICY_VERSION = "verified_exact_v1"
CHUNK = 250
LEASE = max(2, int(os.getenv("RECON_LEASE_SECONDS", "120")))
REASONS = {
    ("ORDER","MATCHED"): "L1_EXACT_ORDER_MATCH",
    ("ORDER","REFUND_MATCHED"): "L1_FULL_REFUND_LINK",
    ("SETTLEMENT","MATCHED"): "L2_EXACT_SETTLEMENT_MATCH",
}
POLICIES = ("custom_v1", "reconriver_mixed_v1")

def validate_opt_in(policy, actor):
    if policy not in POLICIES:
        raise HTTPException(422, "Automatic approval requires a configured policy.")
    if not actor or not actor.strip() or len(actor.strip()) > 100:
        raise HTTPException(422, "Enter the requesting operator's name.")
    return actor.strip()

def enqueue(c, rid, actor, reason, origin):
    return c.execute(insert(AutoJob).values(run_id=rid, requested_by=actor, reason=reason,
        origin=origin, policy_version=POLICY_VERSION, status="waiting" if origin=="on_complete" else "queued",
        last_ordinal=-1, processed=0, approved=0, skipped=0, attempts=0, created=time.time()
    ).returning(AutoJob.id)).scalar_one()

def public_job(row):
    return {k:v for k,v in dict(row).items() if k != "lease_token"}

def get_run(c, rid):
    row = c.execute(select(Run.__table__).where(Run.id == rid)).mappings().first()
    if not row: raise HTTPException(404, "Run not found.")
    return dict(row)

def get_job(c, jid):
    row = c.execute(select(AutoJob.__table__).where(AutoJob.id == jid)).mappings().first()
    if not row: raise HTTPException(404, "Approval job not found.")
    return dict(row)

def eligible_evidence(row, policy):
    """Return a reason and verified source identity tuples, or a skip reason."""
    if row["status"] != "pending":
        return ("exception_requires_review" if row["status"]=="exception" else "already_reviewed"), []
    e = row["evidence"]
    if policy not in POLICIES or e.get("policy") != policy:
        return "policy_not_configured", []
    if REASONS.get((row["scope"],row["outcome"])) != row["reason_code"]:
        return "outcome_not_allowlisted", []
    if e.get("issues"):
        return "unresolved_issues", []
    try:
        diff = Decimal(str(e["difference"]))
        if not diff.is_finite() or diff != 0: return "nonzero_difference", []
    except (KeyError, InvalidOperation, ValueError):
        return "missing_difference", []
    records = {r["id"]:r for r in e.get("records", []) if "id" in r}
    ids = e.get("allocation_ids", [])
    if not ids or len(set(ids)) != len(ids): return "invalid_allocation_evidence", []
    keys = []
    for sid in ids:
        r = records.get(sid)
        if not r or r.get("invalid") or r.get("kind") not in ("internal","processor","bank"):
            return "invalid_allocation_evidence", []
        external = r.get("data",{}).get("record_id")
        if not external: return "invalid_allocation_evidence", []
        keys.append((row["scope"],r["kind"],external,sid))
    if len({k[:3] for k in keys}) != len(keys): return "duplicate_source_in_result", []
    return "eligible", keys

def plan(c, rid, policy):
    """Block all competing pending claims within this run rather than choosing a winner."""
    candidates, claims = {}, Counter()
    query = select(Result.id, Result.scope, Result.status, Result.outcome, Result.reason_code,
                   Result.evidence).where(Result.run_id == rid)
    for row in c.execute(query).mappings():
        reason, keys = eligible_evidence(row, policy)
        candidates[row["id"]] = (reason, keys)
        if reason == "eligible":
            claims.update(k[:3] for k in keys)
    for gid, (reason, keys) in list(candidates.items()):
        if reason == "eligible" and any(claims[k[:3]] > 1 for k in keys):
            candidates[gid] = ("competing_match_in_run", [])
    return candidates

def existing_keys(c, keys):
    found = set()
    keys = list(set(keys))
    for i in range(0,len(keys),200):
        found.update(c.execute(select(Allocation.scope, Allocation.kind, Allocation.external_id)
            .where(tuple_(Allocation.scope,Allocation.kind,Allocation.external_id).in_(keys[i:i+200]))).all())
    settlement = [(kind, external) for scope, kind, external in keys if scope == "SETTLEMENT"]
    for i in range(0, len(settlement), 200):
        chunk = settlement[i:i+200]
        for model in (SettlementClaim, SettlementOwnership):
            found.update(("SETTLEMENT", kind, external) for kind, external in c.execute(
                select(model.kind, model.external_id).where(tuple_(model.kind, model.external_id).in_(chunk))))
    return found

class OptIn(BaseModel):
    actor: str = Field(min_length=1,max_length=100)
    reason: str = Field(min_length=1,max_length=2000)
    confirm: Literal[True]

def clean_request(body):
    actor = identity(body.actor.strip())
    reason = body.reason.strip()
    if not actor or not reason: raise HTTPException(422, "Name and reason are required.")
    return actor, reason

@router.get("/api/runs/{rid}/auto-approval/preview")
def preview(rid: int):
    with engine.connect() as c:
        run = get_run(c,rid)
        if run["status"] != "completed": raise HTTPException(409,"Wait for reconciliation to finish.")
        candidates = plan(c,rid,run["policy"])
        used = existing_keys(c, (k[:3] for reason,keys in candidates.values()
                                 if reason=="eligible" for k in keys))
        counts = Counter()
        for reason, keys in candidates.values():
            if reason=="eligible" and any(k[:3] in used for k in keys):
                reason="source_already_allocated"
            counts[reason] += 1
        return {"policy_version":POLICY_VERSION, "policy_supported":run["policy"] in POLICIES and run["rules_version"] == RULES_VERSION,
                "counts":dict(counts), "total":len(candidates)}

@router.post("/api/runs/{rid}/auto-approval")
def request_job(rid: int, body: OptIn):
    from sqlalchemy.exc import IntegrityError
    actor, reason = clean_request(body)
    try:
        with engine.begin() as c:
            run = get_run(c,rid)
            if run["status"] != "completed": raise HTTPException(409,"Wait for reconciliation to finish.")
            validate_opt_in(run["policy"],actor)
            if run["rules_version"] != RULES_VERSION:
                raise HTTPException(409,"Matching rules version changed. Create a new run.")
            old = c.execute(select(AutoJob.__table__).where(AutoJob.run_id==rid)).mappings().first()
            if old: return public_job(old)
            jid=enqueue(c,rid,actor,reason,"manual")
            audit(c,"auto_approval_requested",rid,actor,{"job_id":jid,"policy_version":POLICY_VERSION,"reason":reason})
            return public_job(get_job(c,jid))
    except IntegrityError:
        with engine.connect() as c:
            old = c.execute(select(AutoJob.__table__).where(AutoJob.run_id==rid)).mappings().first()
            if old: return public_job(old)
        raise HTTPException(409,"Concurrent request. Refresh.")

@router.get("/api/runs/{rid}/auto-approval")
def job_for_run(rid: int):
    with engine.connect() as c:
        get_run(c,rid)
        row=c.execute(select(AutoJob.__table__).where(AutoJob.run_id==rid)).mappings().first()
        return public_job(row) if row else None

@router.get("/api/auto-approval-jobs/{jid}/items")
def job_items(jid: int, status: str="skipped", offset: int=Query(0,ge=0),
              limit: int=Query(50,ge=1,le=200)):
    if status not in ("approved","skipped"): raise HTTPException(422,"Unknown item status.")
    with engine.connect() as c:
        get_job(c,jid)
        query=select(AutoItem.result_id,AutoItem.status,AutoItem.reason,Result.work_key,Result.scope) \
            .join(Result,Result.id==AutoItem.result_id).where(AutoItem.job_id==jid,AutoItem.status==status)
        total=c.scalar(select(func.count()).select_from(query.subquery()))
        return {"total":total,"rows":[dict(r) for r in c.execute(query.order_by(Result.ordinal)
            .offset(offset).limit(limit)).mappings()]}

@router.post("/api/auto-approval-jobs/{jid}/retry")
def retry(jid: int):
    with engine.begin() as c:
        n=c.execute(update(AutoJob).where(AutoJob.id==jid,AutoJob.status=="failed").values(
            status="queued",error=None,lease_token=None,lease_until=None)).rowcount
        if n != 1: raise HTTPException(409,"Only failed approval jobs can be retried.")
        audit(c,"auto_approval_retried",jid,identity(),{})
        return public_job(get_job(c,jid))

def available(now):
    return or_(AutoJob.status=="queued", AutoJob.status=="waiting",
               (AutoJob.status=="running") & (AutoJob.lease_until<now))

def claim_job():
    now,token=time.time(),uuid.uuid4().hex
    with engine.begin() as c:
        jid=c.scalar(select(AutoJob.id).join(Run,Run.id==AutoJob.run_id)
            .where(available(now),Run.status=="completed").order_by(AutoJob.id).limit(1))
        if jid is None: return None
        n=c.execute(update(AutoJob).where(AutoJob.id==jid,available(now)).values(
            status="running",lease_token=token,lease_until=now+LEASE,attempts=AutoJob.attempts+1,
            error=None)).rowcount
        return (jid,token) if n==1 else None

def fence(c,jid,token,**values):
    return c.execute(update(AutoJob).where(AutoJob.id==jid,AutoJob.status=="running",
        AutoJob.lease_token==token).values(**values)).rowcount==1

def insert_allocations(c, rows):
    if not rows: return Counter()
    dialect=c.dialect.name
    factory=pg_insert if dialect=="postgresql" else sqlite_insert if dialect=="sqlite" else None
    if factory is None: raise ValueError("Unsupported database for automatic approval.")
    inserted=Counter()
    for i in range(0,len(rows),500):
        stmt=factory(Allocation).values(rows[i:i+500]).on_conflict_do_nothing().returning(Allocation.result_id)
        inserted.update(c.scalars(stmt).all())
    return inserted

def process_job(jid,token,stopping=lambda:False):
    try:
        with engine.connect() as c:
            job=get_job(c,jid)
            run=get_run(c,job["run_id"])
            if job["policy_version"] != POLICY_VERSION or run["rules_version"] != RULES_VERSION:
                raise ValueError("Approval or matching rules version changed. Create a new run.")
            validate_opt_in(run["policy"],job["requested_by"])
            candidates=plan(c,run["id"],run["policy"])
        while True:
            if stopping():
                with engine.begin() as c:
                    fence(c,jid,token,status="queued",lease_token=None,lease_until=None)
                return
            with engine.begin() as c:
                job=get_job(c,jid)
                if job["lease_token"] != token or job["status"]!="running": return
                # Fence before writes. This transaction owns the checkpoint.
                if not fence(c,jid,token,lease_until=time.time()+LEASE): return
                rows=c.execute(select(Result.__table__).where(Result.run_id==run["id"],
                    Result.ordinal>job["last_ordinal"]).order_by(Result.ordinal).limit(CHUNK)
                    .with_for_update()).mappings().all()
                if not rows:
                    fence(c,jid,token,status="completed",finished=time.time(),lease_token=None,lease_until=None)
                    audit(c,"auto_approval_completed",run["id"],"auto-approval",
                          {"job_id":jid,"approved":job["approved"],"skipped":job["skipped"]})
                    return
                decisions, allocations, expected = {}, [], {}
                source_ids=set()
                for row in rows:
                    reason,keys=candidates.get(row["id"],("not_in_plan",[]))
                    if row["status"]!="pending": reason,keys=eligible_evidence(row,run["policy"])
                    decisions[row["id"]]=reason
                    if reason=="eligible":
                        expected[row["id"]]=len(keys)
                        source_ids.update(k[3] for k in keys)
                actual={}
                ids=sorted(source_ids)
                for i in range(0,len(ids),500):
                    for sid,data,kind in c.execute(select(SourceRow.id,SourceRow.data,Batch.kind)
                        .join(Batch,Batch.id==SourceRow.batch_id).where(SourceRow.id.in_(ids[i:i+500]))):
                        actual[sid]=(kind,data.get("record_id"))
                reserved_settlements=set()
                for row in rows:
                    gid=row["id"]
                    if decisions[gid]!="eligible": continue
                    _,keys=candidates[gid]
                    if any(actual.get(sid)!=(kind,external) for _,kind,external,sid in keys):
                        decisions[gid]="source_evidence_changed";expected.pop(gid,None);continue
                    if row["scope"] == "SETTLEMENT":
                        try:
                            reserve_settlement(c, [(kind,external) for _,kind,external,_ in keys], "result", gid)
                            reserved_settlements.add(gid)
                        except OwnershipConflict:
                            decisions[gid]="source_already_allocated";expected.pop(gid,None);continue
                    allocations.extend({"scope":scope,"kind":kind,"external_id":external,
                        "source_row_id":sid,"result_id":gid} for scope,kind,external,sid in keys)
                allocations.sort(key=lambda a:(a["scope"],a["kind"],a["external_id"],a["result_id"]))
                inserted=insert_allocations(c,allocations)
                approved=[]
                for gid,n in expected.items():
                    if inserted[gid]==n:
                        decisions[gid]="approved_verified";approved.append(gid)
                    else: decisions[gid]="source_already_allocated"
                for gid in reserved_settlements.difference(approved):
                    release_settlement(c, "result", gid)
                failed=[gid for gid in expected if gid not in approved and inserted[gid]]
                if failed:
                    c.execute(delete(Allocation).where(Allocation.result_id.in_(failed)))
                if approved:
                    c.execute(update(Result).where(Result.id.in_(approved),Result.status=="pending").values(status="approved"))
                    now=time.time()
                    c.execute(insert(Audit),[{"event":"result_auto_approved","subject":str(gid),
                        "actor":"auto-approval","detail":{"run_id":run["id"],"job_id":jid,
                        "policy_version":POLICY_VERSION,"requested_by":job["requested_by"]},
                        "created":now} for gid in approved])
                items=[{"job_id":jid,"result_id":row["id"],
                        "status":"approved" if row["id"] in approved else "skipped",
                        "reason":decisions[row["id"]]} for row in rows]
                c.execute(insert(AutoItem),items)
                fence(c,jid,token,last_ordinal=rows[-1]["ordinal"],
                      processed=AutoJob.processed+len(rows),approved=AutoJob.approved+len(approved),
                      skipped=AutoJob.skipped+len(rows)-len(approved),lease_until=time.time()+LEASE)
            if os.getenv("RECON_TEST_MODE")=="1" and job["processed"]==0:
                time.sleep(float(os.getenv("RECON_AUTO_TEST_PAUSE","0")))
    except Exception as exc:
        with engine.begin() as c:
            fence(c,jid,token,status="failed",error=str(exc)[:300],lease_token=None,lease_until=None)
        print("Auto approval job",jid,"failed:",type(exc).__name__,file=sys.stderr,flush=True)
