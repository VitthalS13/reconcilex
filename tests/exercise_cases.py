"""Exercise exception handling on a fresh test database only."""
import json, os, tempfile, uuid
from concurrent.futures import ThreadPoolExecutor
from tests.db_target import configure

def main():
    with tempfile.TemporaryDirectory(prefix="rx-cases-") as temp:
        configure(temp)
        from fastapi.testclient import TestClient
        from recon.api import app
        from recon.worker import claim, process
        with TestClient(app) as c:
            files={
              "internal":b"internal_payment_id,merchant_order_id,gross_amount,currency,occurred_at,payment_status\nI1,O1,101,USD,2026-01-01T10:00:00Z,CAPTURED\nI2,O3,100,USD,2026-01-01T10:00:00Z,CAPTURED\nI3,O5,100,USD,2026-01-01T10:00:00Z,CAPTURED\nI3,O5,100,USD,2026-01-01T10:00:00Z,CAPTURED\n",
              "processor":b"processor_transaction_id,merchant_order_id,settlement_batch_id,gross_amount,currency,processor_event_time,processor_status,fee_amount,net_amount,processor_event_type\nP1,O1,B1,100,USD,2026-01-01T11:00:00Z,SETTLED,3.20,96.80,CAPTURE\nP2,O4,B2,100,USD,2026-01-01T11:00:00Z,SETTLED,3.20,96.80,CAPTURE\nP3,O5,B3,100,USD,2026-01-01T11:00:00Z,SETTLED,3.20,96.80,CAPTURE\n",
              "bank":b"bank_entry_id,settlement_batch_id,credited_amount,currency,booked_at,bank_status\nB1E,B1,96.80,USD,2026-01-02T12:00:00Z,CREDITED\nB2E,B2,96.80,USD,2026-01-02T12:00:00Z,CREDITED\nB3E,B3,96.80,USD,2026-01-02T12:00:00Z,CREDITED\n"}
            ids={}
            for kind,data in files.items():
                f={"file":("test.csv",data)}
                m=c.post("/api/inspect",data={"kind":kind},files=f).json()["suggested"]
                r=c.post("/api/batches",data={"kind":kind,"mapping":json.dumps(m)},files=f)
                r.raise_for_status();ids[kind]=r.json()["id"]
            r=c.post("/api/runs",json={**ids,"policy":"custom_v1","request_key":str(uuid.uuid4()),
                "custom":{"currency":"USD","rate":"0.029","fixed":"0.30","window_days":3}})
            r.raise_for_status();rid=r.json()["id"];process(*claim())
            queue=c.get(f"/api/cases?run_id={rid}").json()
            assert queue["total"]==4 and queue["counts"]=={"open":4},queue
            cases={r["work_key"]:r["id"] for r in queue["rows"]}
            gid=cases["O1"]
            detail=c.get(f"/api/cases/{gid}").json()
            iid=next(r["id"] for r in detail["result"]["evidence"]["records"] if r["kind"]=="internal")
            def action(name,version,actor="Alice",reason="Statement reference 42",**kw):
                return c.post(f"/api/cases/{gid}/{name}",json={
                    "version":version,"actor":actor,"reason":reason,**kw})
            assert action("start",0).status_code==200
            assert action("start",0).status_code==409
            proposal={"target_scope":"ORDER","target_key":"O1","edits":[
                {"source_row_id":iid,"field":"amount","value":"100"}],"exclude_ids":[]}
            assert action("propose",1,**{**proposal,"edits":[]}).status_code==422
            pid=next(r["id"] for r in detail["result"]["evidence"]["records"] if r["kind"]=="processor")
            assert action("propose",1,**{**proposal,"edits":[
                {"source_row_id":pid,"field":"amount","value":"101"}]}).status_code==422
            assert action("propose",1,actor="Mallory",**proposal).status_code==409
            assert action("propose",1,**proposal).status_code==200
            assert action("approve",2).status_code==409
            with ThreadPoolExecutor(max_workers=2) as pool:
                codes=list(pool.map(lambda name:action("approve",2,actor=name).status_code,["Bob","Carol"]))
            assert sorted(codes)==[200,409],codes
            import csv, io
            export=list(csv.DictReader(io.StringIO(c.get(f"/api/runs/{rid}/export").text)))
            assert next(r for r in export if r["work_key"]=="O1")["case_state"]=="resolved"
            resolved=c.get(f"/api/cases/{gid}").json()
            assert resolved["case"]["state"]=="resolved"
            assert resolved["result"]["evidence"]["records"][0]["data"]["amount"]=="101"
            assert [e["event"] for e in resolved["events"]]==["started","proposed","resolved"]
            assert c.get(f"/api/cases?run_id={rid}&state=resolved").json()["total"]==1
            assert action("reopen",3,actor="Alice").status_code==200
            assert action("assign",4,assignee="Dana").status_code==200
            assert action("propose",5,actor="Dana",**proposal).status_code==200
            assert action("return",6,actor="Bob").status_code==200
            assert c.get(f"/api/cases/{gid}").json()["case"]["state"]=="investigating"
            # Link an unmatched processor record by correcting its reference.
            missing=cases["O3"]
            assert c.post(f"/api/cases/{missing}/start",json={"actor":"Alice","reason":"Investigate","version":0}).status_code==200
            found=c.get(f"/api/cases/{missing}/sources?q=P2").json()
            assert len(found)==1,found
            link={"actor":"Alice","reason":"Verified processor reference","version":1,
                  "target_scope":"ORDER","target_key":"O3","exclude_ids":[],
                  "edits":[{"source_row_id":found[0]["id"],"field":"reference","value":"O3"}]}
            suggested=c.get(f"/api/cases/{missing}/suggestions").json()
            assert suggested["scope"]=="ORDER"
            candidate=next(x for x in suggested["rows"] if x["data"]["record_id"]=="P2")
            assert "amount" in candidate["shared"] and "currency" in candidate["shared"],candidate
            assert candidate["id"]==found[0]["id"]
            assert c.post(f"/api/cases/{missing}/validate",json={**link,"edits":[]}).status_code==422
            preview=c.post(f"/api/cases/{missing}/validate",json=link)
            assert preview.status_code==200 and preview.json()["outcome"]=="MATCHED",preview.text
            assert c.get(f"/api/cases/{missing}").json()["case"]["version"]==1
            r=c.post(f"/api/cases/{missing}/propose",json=link)
            assert r.status_code==200,r.text
            r=c.post(f"/api/cases/{missing}/approve",json={"actor":"Bob","reason":"Verified","version":2})
            assert r.status_code==200,r.text
            related=cases["O4"]
            covered=c.get(f"/api/cases/{related}").json()
            assert covered["case"]["state"]=="resolved" and covered["case"]["linked_to"]==missing
            assert c.post(f"/api/cases/{related}/reopen",json={"actor":"Bob","reason":"test",
                "version":covered["case"]["version"]}).status_code==409
            assert c.post(f"/api/cases/{missing}/reopen",json={"actor":"Alice","reason":"test",
                "version":3}).status_code==200
            assert c.get(f"/api/cases/{related}").json()["case"]["state"]=="investigating"
            child=c.get(f"/api/cases/{related}").json()["case"]
            parent=c.get(f"/api/cases/{missing}").json()["case"]
            child_proposal={**link,"version":child["version"]}
            assert c.post(f"/api/cases/{related}/propose",json=child_proposal).status_code==200
            assert c.post(f"/api/cases/{missing}/propose",json={**link,
                "version":parent["version"]}).status_code==200
            approval=c.post(f"/api/cases/{missing}/approve",json={"actor":"Bob","reason":"Verified",
                "version":parent["version"]+1})
            assert approval.status_code==200 and related in approval.json()["related_review"],approval.text
            linked=c.post(f"/api/cases/{related}/link",json={"actor":"Carol","reason":"Same evidence",
                "version":child["version"]+1,"parent_id":missing})
            assert linked.status_code==200,linked.text
            parent=c.get(f"/api/cases/{missing}").json()["case"]
            assert c.post(f"/api/cases/{missing}/reopen",json={"actor":"Alice","reason":"Review",
                "version":parent["version"]}).status_code==200
            assert c.get(f"/api/cases/{related}").json()["case"]["state"]=="investigating"
            duplicate=cases["O5"]
            d=c.get(f"/api/cases/{duplicate}").json()
            dup_id=next(r["id"] for r in d["result"]["evidence"]["records"] if r["kind"]=="internal")
            assert c.post(f"/api/cases/{duplicate}/start",json={"actor":"Alice","reason":"Check duplicate","version":0}).status_code==200
            dp={"actor":"Alice","reason":"Source duplicate verified","version":1,"target_scope":"ORDER",
                "target_key":"O5","edits":[],"exclude_ids":[dup_id]}
            r=c.post(f"/api/cases/{duplicate}/propose",json=dp)
            assert r.status_code==200,r.text
            assert c.post(f"/api/cases/{duplicate}/approve",json={"actor":"Bob","reason":"Verified","version":2}).status_code==200
            print("PASS case lifecycle, correction, linking, assignment, return, reopen and audit")
            print("PASS invalid proposal, stale version, self-approval and concurrent approval blocked")

if __name__=="__main__": main()
