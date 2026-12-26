"""Durable checkpoint writer. Restart recomputes the immutable plan and verifies its hash."""
import hashlib, json, os, signal, sys, time, uuid
from sqlalchemy import select, update, insert, or_
from sqlalchemy.exc import OperationalError
from .db import engine, init_db, Run, SourceRow, Result
from .rules import build, RULES_VERSION

CHUNK = 250
LEASE = max(2, int(os.getenv("RECON_LEASE_SECONDS", "120")))
stopping = False

def stop(*_):
    global stopping
    stopping = True

def eligible(now):
    return or_(Run.status == "queued",
               (Run.status == "running") & (Run.lease_until < now))

def claim():
    now, token = time.time(), uuid.uuid4().hex
    with engine.begin() as c:
        rid = c.scalar(select(Run.id).where(eligible(now)).order_by(Run.id).limit(1))
        if rid is None: return None
        changed = c.execute(update(Run).where(Run.id == rid, eligible(now)).values(
            status="running", lease_token=token, lease_until=now + LEASE,
            attempts=Run.attempts + 1, error=None))
        if changed.rowcount != 1: return None
    return rid, token

def read_run(rid):
    with engine.connect() as c:
        return dict(c.execute(select(Run.__table__).where(Run.id == rid)).mappings().one())

def load_rows(run):
    rows = []
    with engine.connect() as c:
        for kind in ("internal", "processor", "bank"):
            q = select(SourceRow.__table__).where(
                SourceRow.batch_id == run["batches"][kind]).order_by(SourceRow.row_number)
            for r in c.execute(q).mappings():
                item = {"id":r["id"], "kind":kind, "source_row":r["row_number"], "data":r["data"]}
                if r["invalid"]:
                    item.update(invalid=r["invalid"], invalid_code=r["invalid_code"])
                rows.append(item)
    return rows

def plan(run):
    if run["rules_version"] != RULES_VERSION:
        raise ValueError("Rules version changed. Create a new run.")
    results = build(load_rows(run), run["policy"], run["config"] or None)
    digest, keys = hashlib.sha256(), set()
    for status, e in results:
        key = (e["result_scope"], e["work_key"])
        if key in keys: raise ValueError("Duplicate result key. Review repeated invalid source IDs.")
        if len(key[1]) > 512: raise ValueError("Result key exceeds 512 characters.")
        keys.add(key)
        digest.update(json.dumps([status, e], sort_keys=True, separators=(",", ":")).encode())
        digest.update(b"\n")
    return results, digest.hexdigest()

def guarded(c, rid, token, **values):
    return c.execute(update(Run).where(Run.id == rid, Run.status == "running",
        Run.lease_token == token).values(**values)).rowcount == 1

def release(rid, token):
    with engine.begin() as c:
        guarded(c, rid, token, status="queued", lease_token=None, lease_until=None)

def process(rid, token):
    try:
        run = read_run(rid)
        results, digest = plan(run)
        total = len(results)
        with engine.begin() as c:
            row = c.execute(select(Run.plan_hash, Run.checkpoint, Run.total).where(
                Run.id == rid, Run.lease_token == token, Run.status == "running")).first()
            if not row: return
            if row.plan_hash and (row.plan_hash != digest or row.total != total):
                raise ValueError("Plan changed since checkpoint. Create a new run.")
            start = row.checkpoint
            if not guarded(c, rid, token, plan_hash=digest, total=total, lease_until=time.time()+LEASE):
                return
        while start < total:
            if stopping:
                release(rid, token)
                return
            end = min(start + CHUNK, total)
            values = []
            for ordinal in range(start, end):
                status, e = results[ordinal]
                values.append({"run_id":rid, "ordinal":ordinal, "scope":e["result_scope"],
                    "work_key":e["work_key"], "status":status, "outcome":e["outcome"],
                    "reason_code":e["reason_code"], "evidence":e})
            with engine.begin() as c:
                ok = c.execute(update(Run).where(Run.id == rid, Run.status == "running",
                    Run.lease_token == token, Run.checkpoint == start).values(
                        checkpoint=end, lease_until=time.time()+LEASE)).rowcount
                if ok != 1: return
                c.execute(insert(Result), values)
            start = end
            if os.getenv("RECON_TEST_MODE") == "1" and start == CHUNK:
                time.sleep(float(os.getenv("RECON_TEST_PAUSE", "0")))
        with engine.begin() as c:
            guarded(c, rid, token, status="completed", finished=time.time(),
                    lease_token=None, lease_until=None)
    except Exception as exc:
        with engine.begin() as c:
            guarded(c, rid, token, status="failed", error=str(exc)[:300],
                    lease_token=None, lease_until=None)
        print("Run", rid, "failed:", type(exc).__name__, file=sys.stderr, flush=True)

def main():
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    init_db()
    once = "--once" in sys.argv
    while not stopping:
        try:
            job = claim()
            if job:
                process(*job)
            else:
                from .auto_approval import claim_job, process_job
                auto = claim_job()
                if auto:
                    process_job(*auto, stopping=lambda: stopping)
                elif not once:
                    time.sleep(0.5)
            if once: return
        except OperationalError as exc:
            print("Database temporarily unavailable:", type(exc).__name__, file=sys.stderr, flush=True)
            if once: raise
            time.sleep(2)

if __name__ == "__main__": main()
