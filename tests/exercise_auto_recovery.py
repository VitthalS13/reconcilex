"""Kill an approval worker after a committed checkpoint, then resume in a fresh process."""
import csv, io, json, os, subprocess, sys, tempfile, time, uuid
from pathlib import Path
from tests.db_target import configure
ROOT=Path(__file__).resolve().parent.parent

def main():
    with tempfile.TemporaryDirectory(prefix="rx-auto-recovery-") as temp:
        configure(temp)
        from fastapi.testclient import TestClient
        from recon.api import app
        from recon.worker import claim, process
        with TestClient(app) as c:
            ids={}
            for kind,name in (("internal","internal_transactions.csv"),("processor","processor_transactions.csv"),("bank","bank_settlements.csv")):
                f={"file":(name,(ROOT/"fixtures/mixed-exceptions"/name).read_bytes())}
                mapping=c.post("/api/inspect",data={"kind":kind},files=f).json()["suggested"]
                r=c.post("/api/batches",data={"kind":kind,"mapping":json.dumps(mapping)},files=f)
                r.raise_for_status();ids[kind]=r.json()["id"]
            r=c.post("/api/runs",json={**ids,"policy":"reconriver_mixed_v1","confirm_synthetic":True,
                "request_key":str(uuid.uuid4()),"auto_approve":True,"auto_actor":"Test operator",
                "confirm_auto_approval":True})
            r.raise_for_status();rid=r.json()["id"];process(*claim())
            env=dict(os.environ,RECON_TEST_MODE="1",RECON_AUTO_TEST_PAUSE="30",RECON_LEASE_SECONDS="2")
            log=open(Path(temp)/"worker.log","w+")
            worker=subprocess.Popen([sys.executable,"-m","recon.worker","--once"],cwd=ROOT,env=env,stdout=log,stderr=log)
            try:
                deadline=time.monotonic()+90
                while time.monotonic()<deadline:
                    job=c.get(f"/api/runs/{rid}/auto-approval").json()
                    if job["processed"]>=250:break
                    if worker.poll() is not None:
                        log.seek(0);raise AssertionError(log.read())
                    time.sleep(.1)
                else:raise AssertionError("No checkpoint")
                worker.kill();worker.wait(timeout=10)
            finally:
                if worker.poll() is None:worker.kill();worker.wait()
            env["RECON_AUTO_TEST_PAUSE"]="0"
            time.sleep(2.2)
            subprocess.run([sys.executable,"-m","recon.worker","--once"],cwd=ROOT,env=env,check=True)
            job=c.get(f"/api/runs/{rid}/auto-approval").json()
            assert job["status"]=="completed" and job["attempts"]==2,job
            assert job["approved"]==1007 and job["skipped"]==237 and job["processed"]==1244,job
            assert c.get(f"/api/auto-approval-jobs/{job['id']}/items?status=approved&limit=1").json()["total"]==1007
            print("PASS approval checkpoint recovery: 1007 approved, 237 skipped, no duplicate decisions")
            log.close()
if __name__=="__main__":main()
