"""Full uploaded failure-recovery fixture, with isolated storage by default."""
import csv, io, json, tempfile, time, uuid
from decimal import Decimal
from pathlib import Path
from tests.db_target import configure

ROOT=Path(__file__).resolve().parent.parent
FIX=ROOT/"fixtures"/"failure-recovery"

def number(v):
    return Decimal(v) if v not in ("",None) else None

def main():
    with tempfile.TemporaryDirectory(prefix="rx-full-auto-") as temp:
        configure(temp)
        from fastapi.testclient import TestClient
        from recon.api import app
        from recon.worker import claim,process
        from recon.auto_approval import claim_job,process_job
        start=time.monotonic()
        with TestClient(app) as c:
            ids={}
            for kind,name in (("internal","internal_transactions.csv"),("processor","processor_transactions.csv"),("bank","bank_settlements.csv")):
                f={"file":(name,(FIX/name).read_bytes())}
                r=c.post("/api/inspect",data={"kind":kind},files=f);r.raise_for_status()
                b=c.post("/api/batches",data={"kind":kind,"mapping":json.dumps(r.json()["suggested"])},files=f)
                b.raise_for_status();ids[kind]=b.json()["id"]
            r=c.post("/api/runs",json={**ids,"policy":"reconriver_mixed_v1","confirm_synthetic":True,
                "request_key":str(uuid.uuid4()),"auto_approve":True,"auto_actor":"Test operator","confirm_auto_approval":True})
            r.raise_for_status();rid=r.json()["id"]
            process(*claim())
            before=c.get(f"/api/runs/{rid}/metrics").json()["counts"]
            preview=c.get(f"/api/runs/{rid}/auto-approval/preview").json()
            job=claim_job();assert job
            process_job(*job)
            result=c.get(f"/api/runs/{rid}/auto-approval").json()
            after=c.get(f"/api/runs/{rid}/metrics").json()["counts"]
            assert before=={"pending":10813,"exception":556},before
            assert preview["counts"]=={"eligible":10813,"exception_requires_review":556},preview
            assert result["status"]=="completed" and result["approved"]==10813 and result["skipped"]==556,result
            assert after=={"approved":10813,"exception":556},after
            actual={}
            export=c.get(f"/api/runs/{rid}/export");export.raise_for_status()
            for row in csv.DictReader(io.StringIO(export.text)):
                key=(row["scope"],row["work_key"]);assert key not in actual
                actual[key]=(row["outcome"],row["reason_code"],number(row["difference"]))
            with (FIX/"expected_reconciliation.csv").open(encoding="utf-8-sig",newline="") as f:
                expected={(r["result_scope"],r["work_key"]):(r["expected_outcome"],r["expected_reason_code"],
                    number(r["expected_difference"])) for r in csv.DictReader(f)}
            assert actual==expected
            print("Before",before,"After",after)
            print(f"PASS {len(actual)}/{len(expected)} outcomes, reasons and differences; {time.monotonic()-start:.2f}s")

if __name__=="__main__":main()
