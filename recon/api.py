import csv, io, json, re, time, uuid
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path
from typing import Literal
from fastapi import FastAPI, File, Form, UploadFile, HTTPException, Query
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
import os
from .auth import guard, identity, principal, MODE as AUTH_MODE, router as auth_router
from .http_limits import RequestBodyLimit
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select, insert, update, func, or_
from sqlalchemy.exc import IntegrityError
from .auto_approval import (router as auto_router, validate_opt_in, enqueue, AutoJob)
from .db import engine, init_db, Batch, SourceRow, Run, Result, Allocation, Audit, Case, audit
from .ingest import KINDS, MAX_BYTES, read_csv, validate_mapping, fingerprint, convert, flag_conflicting_ids
from .mapping import FIELDS, suggest_fields
from .rules import RULES_VERSION
from .comparison import compare_runs, comparison_query, present
from .policy_gate import evaluate_gate
from .settlement_links import validate_links, SettlementLinkRequest
from .settlement_suggestions import suggest as suggest_settlement, SuggestionRequest
from .settlement_reviews import router as settlement_reviews_router
from .settlement_ownership import reserve as reserve_settlement, OwnershipConflict

@asynccontextmanager
async def lifespan(_):
    init_db()
    yield

app = FastAPI(title="ReconcileX Studio", version="2.7.1", lifespan=lifespan,
              docs_url=None if AUTH_MODE == "required" else "/docs",
              redoc_url=None, openapi_url=None if AUTH_MODE == "required" else "/openapi.json")
app.add_middleware(RequestBodyLimit)
app.middleware("http")(guard)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=[
    x.strip() for x in os.getenv("RECON_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if x.strip()])
app.include_router(auth_router)
app.include_router(settlement_reviews_router)

def one(c, model, id):
    row = c.execute(select(model.__table__).where(model.id == id)).mappings().first()
    if not row: raise HTTPException(404, "Not found.")
    return dict(row)

def public_run(r):
    return {k:v for k,v in r.items() if k not in ("lease_token","plan_hash","request_key")}

def public_batch(b):
    return {k:v for k,v in b.items() if k != "fingerprint"}

def file_data(file, kind):
    try:
        data = file.file.read(MAX_BYTES + 1)
        headers, rows = read_csv(data, kind)
        return data, headers, rows
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

@app.get("/api/health")
def health():
    with engine.connect() as c: c.execute(select(1))
    return {"status":"ok", "service":"reconcilex-studio", "version":"2.7.1"}

@app.post("/api/inspect")
def inspect_file(file: UploadFile = File(...), kind: str = Form(...)):
    _, headers, rows = file_data(file, kind)
    return {"headers":headers, "rows":len(rows), "sample":[r for _,r in rows[:5]],
            "suggested":suggest_fields(headers, kind), "fields":FIELDS}

@app.post("/api/batches")
def import_file(file: UploadFile = File(...), kind: str = Form(...), mapping: str = Form(...)):
    data, headers, rows = file_data(file, kind)
    try:
        m = json.loads(mapping)
        validate_mapping(headers, m)
        fp = fingerprint(data, kind, m)
        converted = flag_conflicting_ids(list(convert(rows, m)))
    except (ValueError, TypeError, KeyError) as exc:
        raise HTTPException(422, "Invalid mapping: " + str(exc)) from exc
    try:
        with engine.begin() as c:
            old = c.scalar(select(Batch.id).where(Batch.fingerprint == fp))
            if old: return {"id":old, "already_imported":True}
            bid = c.execute(insert(Batch).values(kind=kind,
                filename=Path(file.filename or "upload.csv").name[:255], fingerprint=fp,
                mapping=m, headers=headers, rows=len(converted),
                invalid_rows=sum(bool(r["invalid"]) for r in converted), created=time.time()
            ).returning(Batch.id)).scalar_one()
            for start in range(0, len(converted), 1000):
                c.execute(insert(SourceRow), [{"batch_id":bid, **r} for r in converted[start:start+1000]])
            audit(c, "batch_imported", bid, identity(),
                  {"kind":kind, "rows":len(converted), "invalid":sum(bool(r["invalid"]) for r in converted)})
        return {"id":bid, "already_imported":False, "rows":len(converted),
                "invalid_rows":sum(bool(r["invalid"]) for r in converted)}
    except IntegrityError as exc:
        with engine.connect() as c:
            old = c.scalar(select(Batch.id).where(Batch.fingerprint == fp))
        if old: return {"id":old, "already_imported":True}
        raise HTTPException(409, "Import conflict. Retry inspection.") from exc

@app.get("/api/batches")
def batches(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    with engine.connect() as c:
        rows = c.execute(select(Batch.__table__).order_by(Batch.id.desc()).offset(offset).limit(limit)).mappings()
        return [public_batch(dict(r)) for r in rows]

@app.get("/api/batches/{bid}/rows")
def batch_rows(bid: int, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200)):
    with engine.connect() as c:
        one(c, Batch, bid)
        return [dict(r) for r in c.execute(select(SourceRow.__table__).where(SourceRow.batch_id == bid)
            .order_by(SourceRow.row_number).offset(offset).limit(limit)).mappings()]

@app.post("/api/settlement-links/validate")
def validate_settlement_links(body: SettlementLinkRequest):
    with engine.connect() as c:
        return validate_links(c, body)


@app.post("/api/settlement-links/suggest")
def suggest_settlement_links(body: SuggestionRequest):
    with engine.connect() as c:
        return suggest_settlement(c, body)


class CustomPolicy(BaseModel):
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    rate: Decimal = Field(ge=0, le=1, max_digits=12, decimal_places=8)
    fixed: Decimal = Field(ge=0, le=1000000, max_digits=15, decimal_places=6)
    window_days: int = Field(ge=0, le=365)
    minor_units: int = Field(default=2, ge=0, le=3)
    refund_fee: Decimal | None = Field(default=None, ge=0, le=1000000, max_digits=15, decimal_places=6)

class RunInput(BaseModel):
    internal: int = Field(gt=0)
    processor: int = Field(gt=0)
    bank: int = Field(gt=0)
    request_key: str = Field(min_length=8, max_length=100)
    policy: Literal["strict", "reconriver_mixed_v1", "custom_v1", "grouped_v1", "refunds_v1"] = "strict"
    custom: CustomPolicy | None = None
    confirm_synthetic: bool = False
    auto_approve: bool = False
    auto_actor: str | None = Field(default=None, max_length=100)
    confirm_auto_approval: bool = False

    @model_validator(mode="after")
    def valid_policy(self):
        if self.policy in ("custom_v1", "grouped_v1", "refunds_v1") and not self.custom:
            raise ValueError("Custom policy settings are required.")
        if self.policy not in ("custom_v1", "grouped_v1", "refunds_v1") and self.custom:
            raise ValueError("Custom settings require a custom, grouped or refunds policy.")
        if self.policy == "refunds_v1":
            if self.custom.refund_fee is None:
                raise ValueError("Configure an explicit refund fee.")
            quantum = Decimal(1).scaleb(-self.custom.minor_units)
            if self.custom.refund_fee != self.custom.refund_fee.quantize(quantum):
                raise ValueError("Refund fee must use the configured currency precision.")
        elif self.custom and self.custom.refund_fee is not None:
            raise ValueError("Refund fee requires refunds_v1.")
        if self.policy == "reconriver_mixed_v1" and not self.confirm_synthetic:
            raise ValueError("Confirm the synthetic-only policy.")
        if self.auto_approve:
            if not self.confirm_auto_approval:
                raise ValueError("Confirm automatic approval.")
            validate_opt_in(self.policy, self.auto_actor)
        elif self.auto_actor or self.confirm_auto_approval:
            raise ValueError("Automatic approval settings require opt-in.")
        return self

@app.post("/api/runs")
def create_run(body: RunInput):
    if body.auto_approve:
        user = principal.get()
        if user and user["role"] not in ("reviewer", "admin"):
            raise HTTPException(403, "Automatic approval requires a reviewer.")
        body.auto_actor = identity(body.auto_actor)
    ids = {k:getattr(body,k) for k in KINDS}
    config = body.custom.model_dump(mode="json", exclude_none=True) if body.custom else {}
    try:
        with engine.begin() as c:
            existing = c.execute(select(Run.__table__).where(
                Run.request_key == body.request_key)).mappings().first()
            if existing:
                if existing["batches"] != ids or existing["policy"] != body.policy or existing["config"] != config:
                    raise HTTPException(409, "Request key was used for different inputs.")
                auto = c.execute(select(AutoJob.__table__).where(AutoJob.run_id == existing["id"],
                    AutoJob.origin == "on_complete")).mappings().first()
                if bool(auto) != body.auto_approve or (auto and auto["requested_by"] != body.auto_actor.strip()):
                    raise HTTPException(409, "Request key was used with different approval settings.")
                return public_run(dict(existing))
            count = 0
            for kind, bid in ids.items():
                b = one(c, Batch, bid)
                if b["kind"] != kind: raise HTTPException(422, "Incorrect batch kind for " + kind)
                count += b["rows"]
            if count > 100000:
                raise HTTPException(422, "This version supports 100,000 total source rows per run.")
            rid = c.execute(insert(Run).values(request_key=body.request_key, batches=ids,
                policy=body.policy, config=config, rules_version=RULES_VERSION, status="queued",
                created=time.time(), checkpoint=0, attempts=0).returning(Run.id)).scalar_one()
            audit(c, "run_queued", rid, identity(), {"batches":ids,"policy":body.policy})
            if body.auto_approve:
                actor = validate_opt_in(body.policy, body.auto_actor)
                jid = enqueue(c, rid, actor, "Operator opted in when creating the run.", "on_complete")
                audit(c, "auto_approval_requested", rid, actor, {"job_id":jid,"origin":"on_complete"})
            return public_run(one(c, Run, rid))
    except IntegrityError as exc:
        raise HTTPException(409, "Concurrent request. Retry with the same request key.") from exc

@app.get("/api/runs")
def runs(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    with engine.connect() as c:
        return [public_run(dict(r)) for r in c.execute(select(Run.__table__)
            .order_by(Run.id.desc()).offset(offset).limit(limit)).mappings()]

@app.get("/api/run-comparisons")
def run_comparison(left: int = Query(..., gt=0), right: int = Query(..., gt=0),
                   scope: str = "", changed_only: bool = True,
                   offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200)):
    if scope not in ("", "ORDER", "SETTLEMENT"):
        raise HTTPException(422, "Invalid scope.")
    with engine.connect() as c:
        return compare_runs(c, left, right, scope, changed_only, offset, limit)

@app.get("/api/run-comparisons/gate")
def comparison_gate(left: int = Query(..., gt=0), right: int = Query(..., gt=0),
                    max_no_longer_matched: int = Query(..., ge=0),
                    max_removed: int = Query(..., ge=0), scope: str = ""):
    if scope not in ("", "ORDER", "SETTLEMENT"):
        raise HTTPException(422, "Invalid scope.")
    with engine.connect() as c:
        return evaluate_gate(c, left, right, max_no_longer_matched, max_removed, scope)

@app.get("/api/run-comparisons/export")
def export_comparison(left: int = Query(..., gt=0), right: int = Query(..., gt=0),
                      scope: str = "", changed_only: bool = True):
    if scope not in ("", "ORDER", "SETTLEMENT"):
        raise HTTPException(422, "Invalid scope.")
    # Validate before sending response headers.
    with engine.connect() as c:
        comparison_query(c, left, right, scope, changed_only)

    def lines():
        buf = io.StringIO()
        writer = csv.writer(buf)
        fields = ("id", "status", "outcome", "reason_code", "currency", "expected",
                  "received", "difference", "group_review_required")
        writer.writerow(["left_run", "right_run", "scope", "work_key", "change"] +
                        [side + "_" + field for side in ("left", "right") for field in fields])
        yield buf.getvalue()
        with engine.connect() as c:
            _, query, _ = comparison_query(c, left, right, scope, changed_only)
            with c.execution_options(stream_results=True).execute(query) as rows:
                for raw in rows.mappings():
                    row = present(raw)
                    cells = [left, right, safe_text(row["scope"]), safe_text(row["work_key"]),
                             safe_text(row["change"])]
                    for side in ("left", "right"):
                        item = row[side] or {}
                        for field in fields:
                            value = item.get(field)
                            if field in ("expected", "received", "difference"):
                                cells.append(numeric_cell(value))
                            elif field == "group_review_required":
                                cells.append("" if value is None else str(value).lower())
                            else:
                                cells.append(safe_text(value))
                    buf.seek(0)
                    buf.truncate(0)
                    writer.writerow(cells)
                    yield buf.getvalue()

    return StreamingResponse(lines(), media_type="text/csv", headers={
        "Content-Disposition": f'attachment; filename="reconcilex-comparison-{left}-{right}.csv"',
        "Cache-Control": "no-store"})

@app.get("/api/runs/{rid}")
def run_detail(rid: int):
    with engine.connect() as c: return public_run(one(c, Run, rid))

@app.post("/api/runs/{rid}/retry")
def retry(rid: int):
    with engine.begin() as c:
        n = c.execute(update(Run).where(Run.id == rid, Run.status == "failed").values(
            status="queued", error=None, lease_token=None, lease_until=None)).rowcount
        if n != 1: raise HTTPException(409, "Only failed runs can be retried.")
        audit(c, "run_retried", rid, identity(), {})
    return {"id":rid, "status":"queued"}

def result_query(rid, scope, status, q):
    query = select(Result.__table__).where(Result.run_id == rid)
    if scope: query = query.where(Result.scope == scope)
    if status: query = query.where(Result.status == status)
    if q:
        term = "%" + q.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
        query = query.where(or_(Result.work_key.ilike(term, escape="!"),
            Result.outcome.ilike(term, escape="!"), Result.reason_code.ilike(term, escape="!")))
    return query

def complete(c, rid):
    r = one(c, Run, rid)
    if r["status"] != "completed": raise HTTPException(409, "Results are available after completion.")
    return r

@app.get("/api/runs/{rid}/results")
def results(rid: int, scope: str = "", status: str = "", q: str = Query("", max_length=120),
            offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200)):
    if scope not in ("", "ORDER", "SETTLEMENT") or status not in ("","pending","exception","approved","rejected"):
        raise HTTPException(422, "Invalid filter.")
    with engine.connect() as c:
        complete(c, rid)
        query = result_query(rid, scope, status, q)
        total = c.scalar(select(func.count()).select_from(query.subquery()))
        rows = [dict(r) for r in c.execute(query.order_by(Result.ordinal)
            .offset(offset).limit(limit)).mappings()]
        return {"total":total, "rows":rows}

@app.get("/api/runs/{rid}/metrics")
def metrics(rid: int):
    with engine.connect() as c:
        run = one(c, Run, rid)
        counts = dict(c.execute(select(Result.status, func.count()).where(Result.run_id == rid)
            .group_by(Result.status)).all())
        scopes = dict(c.execute(select(Result.scope, func.count()).where(Result.run_id == rid)
            .group_by(Result.scope)).all())
        outcomes = dict(c.execute(select(Result.outcome, func.count()).where(Result.run_id == rid)
            .group_by(Result.outcome)).all())
        return {"run":public_run(run), "counts":counts, "scopes":scopes, "outcomes":outcomes}

class Decision(BaseModel):
    action: Literal["approve","reject"]
    actor: str = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=1, max_length=2000)
    confirm_group: bool = False

@app.post("/api/results/{gid}/decision")
def decide(gid: int, body: Decision):
    actor, reason = identity(body.actor.strip()), body.reason.strip()
    if not actor or not reason: raise HTTPException(422, "Reviewer and reason are required.")
    try:
        with engine.begin() as c:
            result = one(c, Result, gid)
            complete(c, result["run_id"])
            allowed = ("pending",)
            if result["status"] not in allowed: raise HTTPException(409, "Result is not eligible.")
            evidence = result["evidence"]
            if body.action == "approve" and evidence.get("group_review_required") and not body.confirm_group:
                raise HTTPException(422, "Confirm the group evidence and unresolved individual pairings before approval.")
            if body.action == "approve" and (result["outcome"] not in ("MATCHED","REFUND_MATCHED")
                                             or evidence.get("issues")):
                raise HTTPException(409, "Unverified evidence cannot be approved.")
            target = "approved" if body.action == "approve" else "rejected"
            changed = c.execute(update(Result).where(Result.id == gid, Result.status.in_(allowed))
                .values(status=target)).rowcount
            if changed != 1: raise HTTPException(409, "Result changed. Refresh.")
            if body.action == "approve":
                ids = sorted(set(evidence.get("allocation_ids", [])))
                if not ids: raise HTTPException(409, "No allocatable source records.")
                sources = []
                for start in range(0, len(ids), 500):
                    sources.extend(c.execute(select(SourceRow.id, SourceRow.data, Batch.kind)
                        .join(Batch, SourceRow.batch_id == Batch.id)
                        .where(SourceRow.id.in_(ids[start:start+500]))).all())
                if len(sources) != len(ids): raise HTTPException(409, "Source evidence is missing.")
                if result["scope"] == "SETTLEMENT":
                    reserve_settlement(c, [(kind, data["record_id"]) for i, data, kind in sources], "result", gid)
                c.execute(insert(Allocation), [{"source_row_id":i, "result_id":gid,
                    "scope":result["scope"], "kind":kind, "external_id":data["record_id"]} for i, data, kind in sources])
            audit(c, "result_" + target, gid, actor, {"reason":reason,"run_id":result["run_id"],
                "group_confirmed":bool(body.confirm_group and evidence.get("group_review_required"))})
        return {"status":target}
    except (IntegrityError, OwnershipConflict) as exc:
        raise HTTPException(409, "A source record was already approved in another result or settlement review.") from exc

def safe_text(v):
    s = "" if v is None else str(v)
    return "'" + s if s.startswith(("\t", "\r", "\n")) or s.lstrip().startswith(("=", "+", "-", "@")) else s

def numeric_cell(v):
    if v is None: return ""
    s = str(v)
    return s if re.fullmatch(r"-?\d+(?:\.\d+)?", s) else safe_text(s)

@app.get("/api/runs/{rid}/export")
def export(rid: int):
    with engine.connect() as c: complete(c, rid)
    def lines():
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["scope","work_key","status","outcome","reason_code","currency",
                         "expected","received","difference","policy","case_state","case_assignee",
                         "resolution_scope","resolution_reference","resolution_outcome","linked_to"])
        yield buf.getvalue()
        with engine.connect() as c:
            run = one(c, Run, rid)
            query = select(Result.__table__, Case.state.label("case_state"), Case.assignee.label("case_assignee"),
                Case.validation.label("case_validation"), Case.linked_to.label("linked_to")).outerjoin(
                Case, Case.result_id == Result.id).where(Result.run_id == rid).order_by(Result.ordinal)
            for r in c.execute(query).mappings():
                buf.seek(0); buf.truncate(0)
                e = r["evidence"]
                state = r["case_state"] or ("open" if r["outcome"] not in ("MATCHED","REFUND_MATCHED") else "")
                validated = (r["case_validation"] or {}) if state == "resolved" else {}
                writer.writerow([safe_text(r["scope"]), safe_text(r["work_key"]), safe_text(r["status"]),
                    safe_text(r["outcome"]), safe_text(r["reason_code"]), safe_text(e.get("currency")),
                    numeric_cell(e.get("expected")), numeric_cell(e.get("received")),
                    numeric_cell(e.get("difference")), safe_text(run["policy"]), safe_text(state),
                    safe_text(r["case_assignee"]), safe_text(validated.get("result_scope")),
                    safe_text(validated.get("work_key")), safe_text(validated.get("outcome")),
                    r["linked_to"] or ""])
                yield buf.getvalue()
    return StreamingResponse(lines(), media_type="text/csv",
        headers={"Content-Disposition":f'attachment; filename="reconcilex-run-{rid}.csv"'})

@app.get("/api/overview")
def overview():
    with engine.connect() as c:
        total_batches = c.scalar(select(func.count()).select_from(Batch))
        total_rows = c.scalar(select(func.coalesce(func.sum(Batch.rows), 0)))
        recent = [public_run(dict(r)) for r in c.execute(select(Run.__table__)
            .order_by(Run.id.desc()).limit(5)).mappings()]
        return {"batches":total_batches, "source_rows":total_rows, "recent_runs":recent}

@app.get("/api/audit")
def audit_log(offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200)):
    with engine.connect() as c:
        return [dict(r) for r in c.execute(select(Audit.__table__).order_by(Audit.id.desc())
            .offset(offset).limit(limit)).mappings()]

from .cases import router as cases_router
app.include_router(cases_router)
app.include_router(auto_router)

class DashboardFiles(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        # Revalidate the dashboard shell and script after application updates.
        response.headers["Cache-Control"] = "no-cache"
        return response

app.mount("/", DashboardFiles(directory=Path(__file__).resolve().parent.parent / "web", html=True), name="web")
