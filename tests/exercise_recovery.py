"""Destructive failure injection runs only against a temporary SQLite database."""
import csv, io, json, os, subprocess, sys, tempfile, time, uuid
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "fixtures/failure-recovery"

def number(v):
    return Decimal(str(v)) if v not in ("", None) else None

def main():
    with tempfile.TemporaryDirectory(prefix="recon-test-") as temp:
        from tests.db_target import configure
        configure(temp)
        from fastapi.testclient import TestClient
        from sqlalchemy import select, func
        from recon.api import app
        from recon.db import engine, Result
        with TestClient(app) as client:
            assert client.get("/api/overview").json()["source_rows"] == 0
            ids = {}
            for kind, name in (("internal","internal_transactions.csv"),
                               ("processor","processor_transactions.csv"),
                               ("bank","bank_settlements.csv")):
                data = (FIX / name).read_bytes()
                inspect = client.post("/api/inspect", data={"kind":kind}, files={"file":(name,data)})
                inspect.raise_for_status()
                mapping = inspect.json()["suggested"]
                response = client.post("/api/batches", data={"kind":kind,"mapping":json.dumps(mapping)},
                                       files={"file":(name,data)})
                response.raise_for_status()
                ids[kind] = response.json()["id"]
                repeat = client.post("/api/batches", data={"kind":kind,"mapping":json.dumps(mapping)},
                                     files={"file":(name,data)})
                assert repeat.json()["id"] == ids[kind] and repeat.json()["already_imported"]
            payload = {**ids,"policy":"reconriver_mixed_v1","confirm_synthetic":True,
                       "request_key":str(uuid.uuid4())}
            response = client.post("/api/runs", json=payload)
            response.raise_for_status()
            rid = response.json()["id"]
            assert client.post("/api/runs",json=payload).json()["id"] == rid
            assert client.get(f"/api/runs/{rid}/results").status_code == 409
            env = dict(os.environ, RECON_TEST_MODE="1", RECON_TEST_PAUSE="30",
                       RECON_LEASE_SECONDS="2")
            log = open(Path(temp)/"worker.log","w+")
            first = subprocess.Popen([sys.executable,"-m","recon.worker","--once"],
                                     cwd=ROOT,env=env,stdout=log,stderr=log)
            try:
                deadline = time.monotonic()+120
                while time.monotonic()<deadline:
                    state = client.get(f"/api/runs/{rid}").json()
                    if state["checkpoint"] >= 250: break
                    if first.poll() is not None:
                        log.seek(0); raise AssertionError("Worker exited early: "+log.read())
                    time.sleep(0.1)
                else: raise AssertionError("No checkpoint before timeout.")
                assert state["status"] == "running"
                checkpoint = state["checkpoint"]
                first.kill()
                first.wait(timeout=10)
            finally:
                if first.poll() is None: first.kill(); first.wait()
            env["RECON_TEST_PAUSE"] = "0"
            time.sleep(max(0, state["lease_until"] - time.time()) + 0.2)
            subprocess.run([sys.executable,"-m","recon.worker","--once"],cwd=ROOT,env=env,check=True)
            state = client.get(f"/api/runs/{rid}").json()
            assert state["status"] == "completed", state
            assert state["attempts"] == 2 and state["checkpoint"] == state["total"], state
            def num(v): return Decimal(str(v)) if v not in ("",None) else None
            with (FIX/"expected_reconciliation.csv").open(newline="",encoding="utf-8-sig") as f:
                expected = {(r["result_scope"],r["work_key"]):
                    (r["expected_outcome"],r["expected_reason_code"],num(r["expected_difference"]))
                    for r in csv.DictReader(f)}
            actual = {}
            with engine.connect() as c:
                for r in c.execute(select(Result.scope,Result.work_key,Result.outcome,
                                          Result.reason_code,Result.evidence).where(Result.run_id==rid)):
                    key=(r.scope,r.work_key)
                    assert key not in actual
                    actual[key]=(r.outcome,r.reason_code,num(r.evidence.get("difference")))
            assert actual.keys() == expected.keys(), (len(actual),len(expected))
            mismatches=[k for k in expected if actual[k]!=expected[k]]
            assert not mismatches, [(k,actual[k],expected[k]) for k in mismatches[:5]]
            assert client.get(f"/api/runs/{rid}/results?scope=SETTLEMENT&limit=1").status_code == 200
            exported = client.get(f"/api/runs/{rid}/export")
            exported.raise_for_status()
            export_rows = list(csv.DictReader(io.StringIO(exported.text)))
            assert len(export_rows)==len(expected)
            assert all(not r["difference"].startswith("'-") for r in export_rows)
            first_pending = client.get(f"/api/runs/{rid}/results?status=pending&limit=1").json()["rows"][0]
            decision={"action":"approve","actor":"test operator","reason":"test"}
            assert client.post(f"/api/results/{first_pending['id']}/decision",json=decision).status_code==200
            assert client.post(f"/api/results/{first_pending['id']}/decision",json=decision).status_code==409
            assert client.get("/api/audit").json()
            print(f"PASS recovery: killed at {checkpoint}, resumed on attempt {state['attempts']}")
            print(f"PASS benchmark: {len(actual)}/{len(expected)} outcomes, reasons and differences")
            print("PASS idempotency, export, review and audit")
            log.close()

if __name__ == "__main__": main()
