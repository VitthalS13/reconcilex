import os
from sqlalchemy import (create_engine, event, Integer, String, Text, Float, JSON,
                        ForeignKey, UniqueConstraint, Index)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

URL = os.getenv("DATABASE_URL", "sqlite:///./reconcilex-studio.db")
engine = create_engine(URL, pool_pre_ping=True,
                       connect_args={"check_same_thread": False, "timeout": 30} if URL.startswith("sqlite") else {})
if URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def sqlite_settings(dbapi, _):
        dbapi.execute("PRAGMA foreign_keys=ON")
        dbapi.execute("PRAGMA busy_timeout=30000")

class Base(DeclarativeBase):
    pass

class Batch(Base):
    __tablename__ = "v2_batches"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))
    filename: Mapped[str] = mapped_column(String(255))
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True)
    mapping: Mapped[dict] = mapped_column(JSON)
    headers: Mapped[list] = mapped_column(JSON)
    rows: Mapped[int] = mapped_column(Integer)
    invalid_rows: Mapped[int] = mapped_column(Integer)
    created: Mapped[float] = mapped_column(Float)

class SourceRow(Base):
    __tablename__ = "v2_source_rows"
    __table_args__ = (UniqueConstraint("batch_id", "row_number"),
                      Index("ix_v2_rows_order", "batch_id", "order_ref"),
                      Index("ix_v2_rows_settlement", "batch_id", "settlement_ref"))
    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("v2_batches.id"), index=True)
    row_number: Mapped[int] = mapped_column(Integer)
    order_ref: Mapped[str] = mapped_column(String(255), default="")
    settlement_ref: Mapped[str] = mapped_column(String(255), default="")
    raw: Mapped[dict] = mapped_column(JSON)
    data: Mapped[dict] = mapped_column(JSON)
    invalid: Mapped[str | None] = mapped_column(Text, nullable=True)
    invalid_code: Mapped[str | None] = mapped_column(String(80), nullable=True)

class Run(Base):
    __tablename__ = "v2_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    request_key: Mapped[str] = mapped_column(String(100), unique=True)
    batches: Mapped[dict] = mapped_column(JSON)
    policy: Mapped[str] = mapped_column(String(40))
    config: Mapped[dict] = mapped_column(JSON)
    rules_version: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), index=True, default="queued")
    created: Mapped[float] = mapped_column(Float)
    finished: Mapped[float | None] = mapped_column(Float, nullable=True)
    checkpoint: Mapped[int] = mapped_column(Integer, default=0)
    total: Mapped[int | None] = mapped_column(Integer, nullable=True)
    plan_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_until: Mapped[float | None] = mapped_column(Float, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

class Result(Base):
    __tablename__ = "v2_results"
    __table_args__ = (UniqueConstraint("run_id", "scope", "work_key"),
                      UniqueConstraint("run_id", "ordinal"),
                      Index("ix_v2_results_filter", "run_id", "scope", "status"))
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("v2_runs.id"), index=True)
    ordinal: Mapped[int] = mapped_column(Integer)
    scope: Mapped[str] = mapped_column(String(20))
    work_key: Mapped[str] = mapped_column(String(512))
    status: Mapped[str] = mapped_column(String(20))
    outcome: Mapped[str] = mapped_column(String(60))
    reason_code: Mapped[str] = mapped_column(String(80))
    evidence: Mapped[dict] = mapped_column(JSON)

class Allocation(Base):
    __tablename__ = "v2_allocations"
    __table_args__ = (UniqueConstraint("scope", "kind", "external_id"),)
    scope: Mapped[str] = mapped_column(String(20), primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))
    external_id: Mapped[str] = mapped_column(String(255))
    source_row_id: Mapped[int] = mapped_column(ForeignKey("v2_source_rows.id"), primary_key=True)
    result_id: Mapped[int] = mapped_column(ForeignKey("v2_results.id"))

class Audit(Base):
    __tablename__ = "v2_audit"
    id: Mapped[int] = mapped_column(primary_key=True)
    event: Mapped[str] = mapped_column(String(50))
    subject: Mapped[str] = mapped_column(String(100))
    actor: Mapped[str] = mapped_column(String(100))
    detail: Mapped[dict] = mapped_column(JSON)
    created: Mapped[float] = mapped_column(Float)

def init_db():
    Base.metadata.create_all(engine)

def audit(conn, event, subject, actor, detail):
    import time
    conn.execute(Audit.__table__.insert().values(event=event, subject=str(subject),
        actor=actor, detail=detail, created=time.time()))

class Case(Base):
    __tablename__ = "v2_exception_cases"
    result_id: Mapped[int] = mapped_column(ForeignKey("v2_results.id"), primary_key=True)
    state: Mapped[str] = mapped_column(String(30), index=True)
    assignee: Mapped[str] = mapped_column(String(100))
    version: Mapped[int] = mapped_column(Integer)
    proposer: Mapped[str | None] = mapped_column(String(100), nullable=True)
    linked_to: Mapped[int | None] = mapped_column(ForeignKey("v2_exception_cases.result_id"), nullable=True)
    proposal: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    validation: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    updated: Mapped[float] = mapped_column(Float)

class CaseEvent(Base):
    __tablename__ = "v2_exception_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    result_id: Mapped[int] = mapped_column(ForeignKey("v2_exception_cases.result_id"), index=True)
    event: Mapped[str] = mapped_column(String(40))
    actor: Mapped[str] = mapped_column(String(100))
    detail: Mapped[dict] = mapped_column(JSON)
    created: Mapped[float] = mapped_column(Float)

class AutoJob(Base):
    __tablename__ = "v3_auto_jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("v2_runs.id"), unique=True)
    origin: Mapped[str] = mapped_column(String(20))
    requested_by: Mapped[str] = mapped_column(String(100))
    reason: Mapped[str] = mapped_column(Text)
    policy_version: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), index=True)
    last_ordinal: Mapped[int] = mapped_column(Integer, default=-1)
    processed: Mapped[int] = mapped_column(Integer, default=0)
    approved: Mapped[int] = mapped_column(Integer, default=0)
    skipped: Mapped[int] = mapped_column(Integer, default=0)
    lease_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_until: Mapped[float | None] = mapped_column(Float, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created: Mapped[float] = mapped_column(Float)
    finished: Mapped[float | None] = mapped_column(Float, nullable=True)

class AutoItem(Base):
    __tablename__ = "v3_auto_items"
    __table_args__ = (UniqueConstraint("job_id", "result_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("v3_auto_jobs.id"), index=True)
    result_id: Mapped[int] = mapped_column(ForeignKey("v2_results.id"))
    status: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str] = mapped_column(String(80))


class SettlementReview(Base):
    __tablename__ = "v4_settlement_reviews"
    __table_args__ = (UniqueConstraint("proposer", "request_key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    proposer: Mapped[str] = mapped_column(String(100))
    request_key: Mapped[str] = mapped_column(String(100))
    digest: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(Text)
    mapping: Mapped[dict] = mapped_column(JSON)
    validation: Mapped[dict] = mapped_column(JSON)
    state: Mapped[str] = mapped_column(String(20), index=True)
    version: Mapped[int] = mapped_column(Integer)
    created: Mapped[float] = mapped_column(Float)
    updated: Mapped[float] = mapped_column(Float)

class SettlementClaim(Base):
    __tablename__ = "v4_settlement_claims"
    kind: Mapped[str] = mapped_column(String(20), primary_key=True)
    external_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    review_id: Mapped[int] = mapped_column(ForeignKey("v4_settlement_reviews.id"), index=True)

class SettlementOwnership(Base):
    __tablename__ = "v5_settlement_ownership"
    kind: Mapped[str] = mapped_column(String(20), primary_key=True)
    external_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    owner_type: Mapped[str] = mapped_column(String(20))
    owner_id: Mapped[int] = mapped_column(Integer, index=True)
