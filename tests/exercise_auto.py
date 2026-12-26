"""Isolated automatic approval, collision and recovery checks."""
import json, os, subprocess, sys, tempfile, time, uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tests.db_target import configure

def main():
    with tempfile.TemporaryDirectory(prefix="rx-auto-test-") as temp:
        configure(temp)
        from fastapi.testclient import TestClient
        from sqlalchemy import select, insert, update, func
        from recon.api import app
        from recon.db import engine, Result, Allocation, AutoJob, AutoItem, Run
        from recon.worker import claim, process
        from recon.auto_approval import claim_job, process_job
        files={
          "internal":b"internal_payment_id,merchant_order_id,gross_amount,currency,occurred_at,payment_status\nI1,O1,100,USD,2026-01-01T10:00:00Z,CAPTURED\nI2,O2,100,USD,2026-01-01T10:00:00Z,CAPTURED\nI3,O3,101,USD,2026-01-01T10:00:00Z,CAPTURED\n",
          "processor":b"processor_transaction_id,merchant_order_id,settlement_batch_id,gross_amount,currency,processor_event_time,processor_status,fee_amount,net_amount,processor_event_type\nP1,O1,B1,100,USD,2026-01-01T11:00:00Z,SETTLED,3.20,96.80,CAPTURE\nP2,O2,B1,100,USD,2026-01-01T11:00:00Z,SETTLED,3.20,96.80,CAPTURE\nP3,O3,B1,100,USD,2026-01-01T11:00:00Z,SETTLED,3.20,96.80,CAPTURE\n",
          "bank":b"bank_entry_id,settlement_batch_id,credited_amount,currency,booked_at,bank_status\nB1E,B1,290.40,USD,2026-01-02T12:00:00Z,CREDITED\n"}
        with TestClient(app) as c:
            ids={}
            for kind,data in files.items():
                f={"file":("test.csv",data)}
                m=c.post("/api/inspect",data={"kind":kind},files=f).json()["suggested"]
                r=c.post("/api/batches",data={"kind":kind,"mapping":json.dumps(m)},files=f)
                r.raise_for_status();ids[kind]=r.json()["id"]
            body={**ids,"policy":"custom_v1","custom":{"currency":"USD","rate":"0.029","fixed":"0.30","window_days":3},
                "request_key":str(uuid.uuid4()),"auto_approve":True,"auto_actor":"Alice","confirm_auto_approval":True}
            assert c.post("/api/runs",json={**body,"confirm_auto_approval":False}).status_code==422
            assert c.post("/api/runs",json={**body,"policy":"strict","custom":None}).status_code==422
            r=c.post("/api/runs",json=body);r.raise_for_status();rid=r.json()["id"]
            assert c.post("/api/runs",json=body).json()["id"]==rid
            assert c.post("/api/runs",json={**body,"auto_approve":False,"auto_actor":None,
                "confirm_auto_approval":False}).status_code==409
            assert claim_job() is None
            process(*claim())
            job=c.get(f"/api/runs/{rid}/auto-approval").json()
            assert job["status"]=="waiting"
            # Inject a competing pending result in the isolated test database.
            with engine.begin() as db:
                original=dict(db.execute(select(Result.__table__).where(Result.run_id==rid,
                    Result.scope=="ORDER",Result.work_key=="O2")).mappings().one())
                db.execute(insert(Result).values(run_id=rid,ordinal=100,scope="ORDER",work_key="TEST-COLLISION",
                    status="pending",outcome=original["outcome"],reason_code=original["reason_code"],
                    evidence=original["evidence"]))
            pre=c.get(f"/api/runs/{rid}/auto-approval/preview").json()
            assert pre["counts"]["competing_match_in_run"]==2,pre
            a=claim_job();assert a
            with ThreadPoolExecutor(max_workers=2) as pool:
                assert list(pool.map(lambda _:claim_job(),range(2)))==[None,None]
            process_job(*a)
            job=c.get(f"/api/runs/{rid}/auto-approval").json()
            assert job["status"]=="completed" and job["approved"]==2 and job["skipped"]==3,job
            assert c.get(f"/api/runs/{rid}/metrics").json()["counts"]=={"approved":2,"exception":1,"pending":2}
            items=c.get(f"/api/auto-approval-jobs/{job['id']}/items").json()
            assert sorted(r["reason"] for r in items["rows"])==["competing_match_in_run","competing_match_in_run","exception_requires_review"]
            assert c.post(f"/api/runs/{rid}/auto-approval",json={"actor":"Alice","reason":"Retry","confirm":True}).json()["id"]==job["id"]
            # A second run cannot allocate the same source records again.
            r=c.post("/api/runs",json={**body,"request_key":str(uuid.uuid4()),"auto_approve":False,
                "auto_actor":None,"confirm_auto_approval":False});r.raise_for_status();rid2=r.json()["id"]
            process(*claim())
            pre=c.get(f"/api/runs/{rid2}/auto-approval/preview").json()
            assert pre["counts"]["source_already_allocated"]==2,pre
            # Older rules versions must never be auto-approved.
            with engine.begin() as db:
                db.execute(update(Run).where(Run.id==rid2).values(rules_version="obsolete"))
            assert not c.get(f"/api/runs/{rid2}/auto-approval/preview").json()["policy_supported"]
            assert c.post(f"/api/runs/{rid2}/auto-approval",json={"actor":"Bob","reason":"Test","confirm":True}).status_code==409
            from recon.rules import RULES_VERSION
            with engine.begin() as db:
                db.execute(update(Run).where(Run.id==rid2).values(rules_version=RULES_VERSION))
            r=c.post(f"/api/runs/{rid2}/auto-approval",json={"actor":"Bob","reason":"Test","confirm":True})
            r.raise_for_status()
            process_job(*claim_job())
            job=c.get(f"/api/runs/{rid2}/auto-approval").json()
            assert job["status"]=="completed" and job["approved"]==1,job
            with engine.connect() as db:
                assert db.scalar(select(func.count()).select_from(AutoItem))==9
            print("PASS opt-in, eligibility, competing claims, allocation conflicts, idempotency and audit")

if __name__=="__main__":main()
