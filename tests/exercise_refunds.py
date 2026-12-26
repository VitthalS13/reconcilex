import json
import tempfile
import uuid
from pathlib import Path
from tests.db_target import configure

def main():
    with tempfile.TemporaryDirectory(prefix="rx-refunds-") as tmp:
        configure(tmp)
        from fastapi.testclient import TestClient
        from recon.api import app
        from recon.worker import claim, process
        from tests.test_refunds import ROOT, CONFIG
        with TestClient(app) as c:
            ids = {}
            for kind in ("internal","processor","bank"):
                data = (ROOT / "fixtures/grouped-refunds" / (kind + ".csv")).read_bytes()
                files = {"file":(kind + ".csv",data)}
                inspected = c.post("/api/inspect",data={"kind":kind},files=files)
                inspected.raise_for_status()
                mapping = inspected.json()["suggested"]
                if kind == "processor":
                    assert mapping["capture_reference"] == "original_capture_id"
                r = c.post("/api/batches",data={"kind":kind,"mapping":json.dumps(mapping)},files=files)
                r.raise_for_status()
                ids[kind] = r.json()["id"]
            body = {**ids,"policy":"refunds_v1","custom":CONFIG,"request_key":str(uuid.uuid4())}
            assert c.post("/api/runs",json={**body,"custom":{k:v for k,v in CONFIG.items() if k!="refund_fee"}}).status_code==422
            assert c.post("/api/runs",json={**body,"auto_approve":True,"auto_actor":"A",
                                          "confirm_auto_approval":True}).status_code==422
            r = c.post("/api/runs",json=body); r.raise_for_status()
            rid = r.json()["id"]
            assert c.post("/api/runs",json=body).json()["id"] == rid
            process(*claim())
            rows = c.get(f"/api/runs/{rid}/results?scope=ORDER").json()["rows"]
            assert len(rows)==1, rows
            e = rows[0]["evidence"]; gid = rows[0]["id"]
            assert e["refund_state"]=="PARTIAL" and len(e["links"])==3, e
            decision = {"action":"approve","actor":"Reviewer","reason":"Checked capture and refund evidence"}
            assert c.post(f"/api/results/{gid}/decision",json=decision).status_code==422
            r = c.post(f"/api/results/{gid}/decision",json={**decision,"confirm_group":True})
            assert r.status_code==200,r.text
            assert c.post(f"/api/results/{gid}/decision",json={**decision,"confirm_group":True}).status_code==409
            assert c.post(f"/api/runs/{rid}/auto-approval",json={"actor":"A","reason":"test","confirm":True}).status_code==422
            print("PASS explicit refund mapping, partial links, manual confirmation, idempotency and auto-approval block")

if __name__=="__main__":
    main()
