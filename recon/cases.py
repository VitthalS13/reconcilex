"""Basic exception investigation. All changes are overlays on immutable source rows."""
import hashlib
import json
import time
from typing import Literal
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select, insert, update, delete, func, or_, cast, String
from sqlalchemy.exc import IntegrityError
from .auth import identity, principal, User
from .db import engine, Case, CaseEvent, Result, Run, SourceRow, Batch, Allocation, audit
from .ingest import canonical, Invalid
from .rules import build
from .worker import load_rows
from .suggestions import find_candidates
from .settlement_ownership import reserve as reserve_settlement, release as release_settlement, OwnershipConflict

router = APIRouter(prefix="/api/cases", tags=["exception cases"])
EDIT_FIELDS = ("amount", "currency", "reference", "settlement_reference", "timestamp",
               "status", "fee", "tax", "event_type", "net_amount")
STATES = ("open", "investigating", "awaiting_approval", "resolved")
# Shared processor financial values can affect both scopes. Require corrected
# source imports for those values until cross-scope policy revalidation exists.
ALLOWED_EDITS = {
    "ORDER": {"internal": ("amount","currency","reference","timestamp","status"),
              "processor": ("reference",)},
    "SETTLEMENT": {"processor": ("settlement_reference",),
                   "bank": ("amount","currency","settlement_reference","timestamp","status")},
}

def one(c, model, key, column=None):
    col = column if column is not None else model.id
    row = c.execute(select(model.__table__).where(col == key)).mappings().first()
    return dict(row) if row else None

def require_result(c, gid):
    r = one(c, Result, gid)
    if not r or r["status"] not in ("exception", "rejected") or r["outcome"] in ("MATCHED", "REFUND_MATCHED"):
        raise HTTPException(404, "Exception result not found.")
    run = one(c, Run, r["run_id"])
    if not run or run["status"] != "completed":
        raise HTTPException(409, "Run must be completed.")
    return r, run

def case_row(c, gid):
    return one(c, Case, gid, Case.result_id)

def event(c, gid, action, actor, detail):
    c.execute(insert(CaseEvent).values(result_id=gid, event=action, actor=actor,
                                      detail=detail, created=time.time()))
    audit(c, "case_" + action, gid, actor, detail)

def actor_name(value):
    value = value.strip()
    if not value:
        raise HTTPException(422, "Enter your name.")
    return value

def reason_text(value):
    value = value.strip()
    if not value:
        raise HTTPException(422, "A reason and evidence reference are required.")
    return value

class Action(BaseModel):
    actor: str = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=1, max_length=2000)
    version: int = Field(ge=0)

class Edit(BaseModel):
    source_row_id: int = Field(gt=0)
    field: str
    value: str = Field(max_length=255)

class Proposal(Action):
    target_scope: Literal["ORDER", "SETTLEMENT"]
    target_key: str = Field(min_length=1, max_length=512)
    edits: list[Edit] = Field(default_factory=list, max_length=50)
    exclude_ids: list[int] = Field(default_factory=list, max_length=50)

def change(c, gid, version, states, **values):
    n = c.execute(update(Case).where(Case.result_id == gid, Case.version == version,
        Case.state.in_(states)).values(**values, version=version + 1, updated=time.time())).rowcount
    if n != 1:
        raise HTTPException(409, "Case changed. Refresh before continuing.")

def validate_proposal(result, run, proposal):
    if run["rules_version"] != "2.0.0":
        raise HTTPException(409, "Rules changed. Create a new reconciliation run.")
    rows = load_rows(run)
    by_id = {r["id"]: r for r in rows}
    excluded = set(proposal["exclude_ids"])
    if len(excluded) != len(proposal["exclude_ids"]):
        raise HTTPException(422, "Duplicate excluded row IDs.")
    original = {r["id"] for r in result["evidence"]["records"]}
    if not excluded <= original:
        raise HTTPException(422, "Only original exception rows can be excluded.")
    for rid in excluded:
        old = by_id[rid]
        if not any(r["id"] not in excluded and r["kind"] == old["kind"] and
                   r["data"].get("record_id") == old["data"].get("record_id") for r in rows):
            raise HTTPException(422, "Cannot exclude source #" + str(rid) +
                " without a retained source with the same kind and ID. Restore it or import corrected data.")
    if proposal["target_key"] == result["work_key"] and result["work_key"].startswith("INVALID:"):
        raise HTTPException(422, "The target is an invalid-row placeholder. Use a real order or settlement "
            "reference with supported corrections. For an uneditable processor timestamp, import corrected data and create a new run.")
    edits = {}
    for e in proposal["edits"]:
        rid, field, value = e["source_row_id"], e["field"], e["value"].strip()
        if rid not in by_id or rid in excluded or field not in EDIT_FIELDS or not value:
            raise HTTPException(422, "Invalid edit. Use a source row from this run and a supported field.")
        if field not in ALLOWED_EDITS[proposal["target_scope"]].get(by_id[rid]["kind"], ()):
            raise HTTPException(422, "This field can affect another scope. Import corrected source data instead.")
        if (rid, field) in edits:
            raise HTTPException(422, "A field can be edited only once per proposal.")
        edits[rid, field] = value
    changed_ids = {rid for rid, _ in edits}
    for rid in changed_ids:
        row = by_id[rid]
        if row.get("invalid_code") == "SOURCE_ROW_ID_CONFLICT" or (
                row.get("invalid") or "").startswith("record_id"):
            raise HTTPException(422, "Conflicting or missing source IDs require a corrected import.")
        data = dict(row["data"])
        data.update({field:value for (i, field),value in edits.items() if i == rid})
        try:
            row["data"] = canonical(data, {k:k for k in data})
        except (Invalid, KeyError, ValueError) as exc:
            raise HTTPException(422, "Corrected row " + str(rid) + ": " + str(exc)) from exc
        row.pop("invalid", None)
        row.pop("invalid_code", None)
    # A quarantined duplicate may become usable after its duplicate is excluded.
    for rid in excluded:
        old = by_id[rid]
        for row in rows:
            if (row["id"] not in excluded and row["kind"] == old["kind"] and
                row["data"].get("record_id") == old["data"].get("record_id") and
                row.get("invalid_code") == "SOURCE_ROW_ID_CONFLICT"):
                try:
                    row["data"] = canonical(row["data"], {k:k for k in row["data"]})
                except (Invalid, KeyError, ValueError) as exc:
                    raise HTTPException(422, "Retained duplicate is invalid: " + str(exc)) from exc
                row.pop("invalid", None)
                row.pop("invalid_code", None)
    try:
        outputs = build([r for r in rows if r["id"] not in excluded], run["policy"], run["config"] or None)
    except (ValueError, KeyError) as exc:
        raise HTTPException(422, "Revalidation failed: " + str(exc)) from exc
    matches = [e for _,e in outputs if e["result_scope"] == proposal["target_scope"]
               and e["work_key"] == proposal["target_key"]]
    if len(matches) != 1:
        raise HTTPException(422, "Target was not found uniquely after revalidation.")
    match = matches[0]
    if match.get("group_review_required"):
        raise HTTPException(422, "Grouped matches require a new run and explicit group review.")
    if match["outcome"] not in ("MATCHED", "REFUND_MATCHED") or match["issues"]:
        detail = "; ".join(match.get("issues", [])) or match.get("reason_code", "Unverified")
        raise HTTPException(422, "Target still fails matching rules: " + detail)
    included = {r["id"] for r in match["records"]}
    if not original <= included | excluded or not changed_ids <= included:
        raise HTTPException(422, "The validated match must account for all original rows and edits.")
    if not original & included:
        raise HTTPException(422, "The validated match must retain an original exception row.")
    for rid in excluded:
        old = by_id[rid]
        if not any(by_id[i]["kind"] == old["kind"] and
                   by_id[i]["data"].get("record_id") == old["data"].get("record_id")
                   for i in included):
            raise HTTPException(422, "Only a duplicate of a retained source ID may be excluded.")
    if proposal["target_scope"] != result["scope"] and not any(
            r["kind"] == "bank" for r in result["evidence"]["records"]):
        raise HTTPException(422, "Target scope must match the original exception.")
    if not match["allocation_ids"]:
        raise HTTPException(422, "Validated match has no allocatable records.")
    return match

def reserve(c, gid, scope, ids):
    ids = sorted(set(ids))
    sources = []
    for start in range(0, len(ids), 500):
        sources.extend(c.execute(select(SourceRow.id, SourceRow.data, Batch.kind)
            .join(Batch, SourceRow.batch_id == Batch.id)
            .where(SourceRow.id.in_(ids[start:start+500]))).all())
    if len(sources) != len(ids):
        raise HTTPException(409, "Source evidence is missing.")
    if scope == "SETTLEMENT":
        reserve_settlement(c, [(kind,data["record_id"]) for i,data,kind in sources], "result", gid)
    c.execute(insert(Allocation), [{"source_row_id":i, "result_id":gid, "scope":scope,
        "kind":kind, "external_id":data["record_id"]} for i,data,kind in sources])

def cover_related(c, result, case, validation, actor):
    """Close only fully covered sibling exceptions in the same immutable run."""
    ids = set(validation["allocation_ids"])
    ordered_ids = sorted(ids)
    keys = set()
    for start in range(0, len(ids), 500):
        chunk = ordered_ids[start:start+500]
        rows = c.execute(select(SourceRow.data, Batch.kind).join(Batch,
            Batch.id == SourceRow.batch_id).where(SourceRow.id.in_(chunk))).all()
        for data, kind in rows:
            if validation["result_scope"] == "ORDER" and data.get("reference"):
                keys.add(data["reference"])
            if validation["result_scope"] == "SETTLEMENT" and data.get("settlement_reference"):
                keys.add(data["settlement_reference"])
            if data.get("record_id"):
                keys.add("INVALID:" + data["record_id"])
                keys.add("MISSING_REF:" + kind + ":" + data["record_id"])
                keys.add("BANK_ONLY:" + data["record_id"])
    covered, waiting = [], []
    keys = sorted(keys)
    for start in range(0, len(keys), 500):
        candidates = c.execute(select(Result.__table__).where(Result.run_id == result["run_id"],
            Result.scope == validation["result_scope"], Result.status.in_(("exception", "rejected")),
            Result.outcome.not_in(("MATCHED", "REFUND_MATCHED")),
            Result.id != result["id"], Result.work_key.in_(keys[start:start+500]))).mappings()
        for other in candidates:
            other_id = other["id"]
            members = {r["id"] for r in other["evidence"]["records"]}
            if not members or not members <= ids:
                continue
            existing = case_row(c, other_id)
            if existing and existing["state"] != "investigating":
                waiting.append(other_id)
                continue
            values = dict(state="resolved", linked_to=result["id"], proposer=case["proposer"],
                          proposal=case["proposal"], validation=validation)
            if existing:
                change(c, other_id, existing["version"], ("investigating",), **values)
            else:
                c.execute(insert(Case).values(result_id=other_id, assignee=case["assignee"],
                    version=1, updated=time.time(), **values))
            event(c, other_id, "covered_by_resolution", actor,
                  {"reason":"Covered by approved case #" + str(result["id"]), "parent":result["id"]})
            covered.append(other_id)
    return covered, waiting

@router.get("")
def queue(run_id: int | None = None, state: str = "", q: str = Query("", max_length=120),
          offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200)):
    if state and state not in STATES:
        raise HTTPException(422, "Unknown case state.")
    case_state = func.coalesce(Case.state, "open")
    base = select(Result.id, Result.run_id, Result.scope, Result.work_key, Result.outcome,
        Result.reason_code, case_state.label("state"), Case.assignee,
        func.coalesce(Case.version, 0).label("version"), Case.updated).outerjoin(
        Case, Case.result_id == Result.id).where(Result.status.in_(("exception", "rejected")),
        Result.outcome.not_in(("MATCHED", "REFUND_MATCHED")))
    if run_id is not None: base = base.where(Result.run_id == run_id)
    if q:
        term = "%" + q.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
        base = base.where(or_(Result.work_key.ilike(term, escape="!"),
            Result.outcome.ilike(term, escape="!"), Result.reason_code.ilike(term, escape="!")))
    with engine.connect() as c:
        grouped = base.subquery()
        counts = dict(c.execute(select(grouped.c.state, func.count())
            .group_by(grouped.c.state)).all())
        if state: base = base.where(case_state == state)
        total = c.scalar(select(func.count()).select_from(base.subquery()))
        rows = [dict(r) for r in c.execute(base.order_by(Result.id.desc())
            .offset(offset).limit(limit)).mappings()]
        return {"total":total, "counts":counts, "rows":rows}

@router.get("/{gid}")
def detail(gid: int):
    with engine.connect() as c:
        result, run = require_result(c, gid)
        case = case_row(c, gid) or {"result_id":gid, "state":"open", "version":0,
                                   "assignee":None, "proposal":None, "validation":None}
        events = [dict(e) for e in c.execute(select(CaseEvent.__table__).where(
            CaseEvent.result_id == gid).order_by(CaseEvent.id)).mappings()]
        return {"result":result, "case":case, "events":events, "policy":run["policy"],
                "edit_fields":EDIT_FIELDS, "allowed_edits":ALLOWED_EDITS}

@router.get("/{gid}/suggestions")
def suggestions(gid: int, limit: int = Query(20, ge=1, le=50)):
    with engine.connect() as c:
        result, run = require_result(c, gid)
        rows = find_candidates(c, run, result, ALLOWED_EDITS[result["scope"]], limit)
        return {"scope":result["scope"], "rows":rows,
                "notice":"Similarity is a search aid. Check original evidence before linking."}

@router.post("/{gid}/validate")
def validate_only(gid: int, body: Proposal):
    actor, reason = identity(actor_name(body.actor)), reason_text(body.reason)
    with engine.connect() as c:
        result, run = require_result(c, gid)
        case = case_row(c, gid)
        if not case or case["state"] != "investigating" or case["version"] != body.version:
            raise HTTPException(409, "Case changed. Refresh.")
        if case["assignee"].casefold() != actor.casefold():
            raise HTTPException(409, "Only the assigned investigator can validate a proposal.")
    match = validate_proposal(result, run, body.model_dump(exclude={"actor","reason","version"}))
    return {"outcome":match["outcome"], "reason_code":match["reason_code"],
            "difference":match["difference"], "target_key":match["work_key"]}

@router.get("/{gid}/sources")
def sources(gid: int, q: str = Query("", max_length=120), kind: str = "",
            offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100)):
    with engine.connect() as c:
        result, run = require_result(c, gid)
        ids = list(run["batches"].values())
        query = select(SourceRow.id, SourceRow.row_number, SourceRow.data, SourceRow.invalid,
                       Batch.kind).join(Batch, Batch.id == SourceRow.batch_id).where(Batch.id.in_(ids))
        if kind:
            if kind not in ("internal", "processor", "bank"):
                raise HTTPException(422, "Unknown source kind.")
            query = query.where(Batch.kind == kind)
        if q:
            term = "%" + q.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
            query = query.where(or_(SourceRow.order_ref.ilike(term, escape="!"),
                SourceRow.settlement_ref.ilike(term, escape="!"),
                SourceRow.data["record_id"].as_string().ilike(term, escape="!")))
        return [dict(r) for r in c.execute(query.order_by(SourceRow.id)
            .offset(offset).limit(limit)).mappings()]

@router.get("/{gid}/source-browser")
def source_browser(gid: int, q: str = Query("", max_length=120), kind: str = "",
                   offset: int = Query(0, ge=0), limit: int = Query(30, ge=1, le=100)):
    if kind and kind not in ("internal", "processor", "bank"):
        raise HTTPException(422, "Unknown source kind.")
    with engine.connect() as c:
        _, run = require_result(c, gid)
        query = select(SourceRow.id, SourceRow.row_number, SourceRow.data, SourceRow.invalid,
                       Batch.kind).join(Batch, Batch.id == SourceRow.batch_id).where(
                           Batch.id.in_(list(run["batches"].values())))
        if kind:
            query = query.where(Batch.kind == kind)
        term = q.strip()
        if term:
            term = "%" + term.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
            fields = ("record_id", "reference", "settlement_reference", "amount", "currency",
                      "timestamp", "status", "event_type", "fee", "net_amount")
            query = query.where(or_(SourceRow.order_ref.ilike(term, escape="!"),
                SourceRow.settlement_ref.ilike(term, escape="!"),
                cast(SourceRow.row_number, String).ilike(term, escape="!"),
                *(SourceRow.data[field].as_string().ilike(term, escape="!") for field in fields)))
        total = c.scalar(select(func.count()).select_from(query.subquery()))
        rows = [dict(r) for r in c.execute(query.order_by(SourceRow.id).offset(offset).limit(limit)).mappings()]
        return {"total":total, "offset":offset, "limit":limit, "rows":rows}

@router.post("/{gid}/start")
def start(gid: int, body: Action):
    actor, reason = identity(actor_name(body.actor)), reason_text(body.reason)
    try:
        with engine.begin() as c:
            require_result(c, gid)
            if body.version != 0 or case_row(c, gid):
                raise HTTPException(409, "Case already started. Refresh.")
            c.execute(insert(Case).values(result_id=gid, state="investigating", assignee=actor,
                                         version=1, updated=time.time()))
            event(c, gid, "started", actor, {"reason":reason})
    except IntegrityError as exc:
        raise HTTPException(409, "Case already started. Refresh.") from exc
    return {"state":"investigating", "version":1}

@router.post("/{gid}/propose")
def propose(gid: int, body: Proposal):
    actor, reason = identity(actor_name(body.actor)), reason_text(body.reason)
    with engine.connect() as c:
        result, run = require_result(c, gid)
        case = case_row(c, gid)
        if not case or case["state"] != "investigating" or case["version"] != body.version:
            raise HTTPException(409, "Case changed. Refresh.")
        if case["assignee"].casefold() != actor.casefold():
            raise HTTPException(409, "Only the assigned investigator can propose a resolution.")
    proposal = body.model_dump(exclude={"actor","reason","version"})
    validation = validate_proposal(result, run, proposal)
    with engine.begin() as c:
        change(c, gid, body.version, ("investigating",), state="awaiting_approval",
               proposer=actor, proposal=proposal, validation=validation)
        event(c, gid, "proposed", actor, {"reason":reason, "proposal":proposal,
                                         "validation":validation})
    return {"state":"awaiting_approval", "version":body.version+1}

@router.post("/{gid}/approve")
def approve(gid: int, body: Action):
    actor, reason = identity(actor_name(body.actor)), reason_text(body.reason)
    with engine.connect() as c:
        result, run = require_result(c, gid)
        case = case_row(c, gid)
        if not case or case["state"] != "awaiting_approval" or case["version"] != body.version:
            raise HTTPException(409, "Case changed. Refresh.")
        if actor.casefold() == case["proposer"].casefold():
            raise HTTPException(409, "A different reviewer must approve the proposal.")
    validation = validate_proposal(result, run, case["proposal"])
    if json.dumps(validation, sort_keys=True) != json.dumps(case["validation"], sort_keys=True):
        raise HTTPException(409, "Validation changed. Return the proposal for review.")
    try:
        with engine.begin() as c:
            change(c, gid, body.version, ("awaiting_approval",), state="resolved")
            reserve(c, gid, validation["result_scope"], validation["allocation_ids"])
            covered, waiting = cover_related(c, result, case, validation, actor)
            event(c, gid, "resolved", actor, {"reason":reason, "proposal":case["proposal"],
                "validation":validation, "covered_cases":covered, "related_review":waiting})
    except (IntegrityError, OwnershipConflict) as exc:
        raise HTTPException(409, "A source record or related case changed. Refresh and review the proposal.") from exc
    return {"state":"resolved", "version":body.version+1, "covered_cases":covered, "related_review":waiting}

@router.post("/{gid}/return")
def return_proposal(gid: int, body: Action):
    actor, reason = identity(actor_name(body.actor)), reason_text(body.reason)
    with engine.begin() as c:
        require_result(c, gid)
        change(c, gid, body.version, ("awaiting_approval",), state="investigating",
               proposer=None, proposal=None, validation=None)
        event(c, gid, "returned", actor, {"reason":reason})
    return {"state":"investigating", "version":body.version+1}

@router.post("/{gid}/reopen")
def reopen(gid: int, body: Action):
    actor, reason = identity(actor_name(body.actor)), reason_text(body.reason)
    with engine.begin() as c:
        require_result(c, gid)
        current = case_row(c, gid)
        if current and current["linked_to"]:
            raise HTTPException(409, "Reopen the parent resolution instead.")
        change(c, gid, body.version, ("resolved",), state="investigating",
               assignee=actor, proposer=None, proposal=None, validation=None)
        children = c.execute(select(Case.__table__).where(Case.linked_to == gid)).mappings().all()
        for child in children:
            change(c, child["result_id"], child["version"], ("resolved",), state="investigating",
                   assignee=actor, linked_to=None, proposer=None, proposal=None, validation=None)
            event(c, child["result_id"], "reopened_with_parent", actor,
                  {"reason":reason, "parent":gid})
        release_settlement(c, "result", gid)
        c.execute(delete(Allocation).where(Allocation.result_id == gid))
        event(c, gid, "reopened", actor, {"reason":reason, "allocations_released":True})
    return {"state":"investigating", "version":body.version+1}

class Assignment(Action):
    assignee: str = Field(min_length=1, max_length=100)

@router.post("/{gid}/assign")
def assign(gid: int, body: Assignment):
    actor, reason, assignee = identity(actor_name(body.actor)), reason_text(body.reason), actor_name(body.assignee)
    if principal.get():
        assignee = assignee.lower()
        with engine.connect() as c:
            user = c.execute(select(User.role).where(User.username == assignee, User.active.is_(True))).scalar()
        if user not in ("analyst", "admin"):
            raise HTTPException(422, "Assign an active analyst or administrator.")
    with engine.begin() as c:
        require_result(c, gid)
        change(c, gid, body.version, ("investigating",), assignee=assignee)
        event(c, gid, "assigned", actor, {"reason":reason, "assignee":assignee})
    return {"state":"investigating", "version":body.version+1}

class LinkResolution(Action):
    parent_id: int = Field(gt=0)

@router.post("/{gid}/link")
def link_resolution(gid: int, body: LinkResolution):
    """Attach an already covered case to an approved resolution without allocating twice."""
    actor, reason = identity(actor_name(body.actor)), reason_text(body.reason)
    try:
        with engine.begin() as c:
            result, _ = require_result(c, gid)
            parent_result, _ = require_result(c, body.parent_id)
            parent, current = case_row(c, body.parent_id), case_row(c, gid)
            if gid == body.parent_id or not parent or parent["state"] != "resolved" or parent["linked_to"]:
                raise HTTPException(409, "Choose a root case with an approved resolution.")
            if not current or current["state"] not in ("investigating", "awaiting_approval"):
                raise HTTPException(409, "Start the case or return its proposal first.")
            if current["state"] == "awaiting_approval" and current["proposer"].casefold() == actor.casefold():
                raise HTTPException(409, "A different reviewer must link this proposal.")
            valid = parent["validation"]
            members = {r["id"] for r in result["evidence"]["records"]}
            if (result["run_id"] != parent_result["run_id"] or not valid or
                result["scope"] != valid["result_scope"] or not members or
                not members <= set(valid["allocation_ids"])):
                raise HTTPException(422, "The approved resolution does not fully cover this case.")
            # Fence concurrent reopening of the parent.
            change(c, body.parent_id, parent["version"], ("resolved",), state="resolved")
            change(c, gid, body.version, ("investigating", "awaiting_approval"),
                state="resolved", linked_to=body.parent_id, proposer=parent["proposer"],
                proposal=parent["proposal"], validation=valid)
            event(c, gid, "linked_resolution", actor, {"reason":reason, "parent":body.parent_id})
            event(c, body.parent_id, "case_linked", actor, {"reason":reason, "child":gid})
    except IntegrityError as exc:
        raise HTTPException(409, "Case changed. Refresh before continuing.") from exc
    return {"state":"resolved", "version":body.version+1}
