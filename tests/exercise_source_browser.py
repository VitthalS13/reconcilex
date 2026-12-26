"""Verify source pagination, search, and invalid-row errors in an isolated DB."""
import json, tempfile, uuid
from tests.db_target import configure

def main():
    with tempfile.TemporaryDirectory(prefix="rx-browser-api-") as temp:
        configure(temp)
        from fastapi.testclient import TestClient
        from recon.api import app
        from recon.worker import claim, process
        internal = "internal_payment_id,merchant_order_id,gross_amount,currency,occurred_at,payment_status\n"
        internal += "".join(f"I{i:03d},O{i:03d},100,USD,2026-01-01T10:00:00Z,CAPTURED\n" for i in range(75))
        internal += "I%X,OPERCENT,100,USD,2026-01-01T10:00:00Z,CAPTURED\n"
        files={"internal":internal,
          "processor":"processor_transaction_id,merchant_order_id,settlement_batch_id,gross_amount,currency,processor_event_time,processor_status,fee_amount,net_amount,processor_event_type\nP_BAD,O_BAD,B_BAD,10,USD,2026-99-99T99:99:99Z,SETTLED,0.30,9.70,CAPTURE\n",
          "bank":"bank_entry_id,settlement_batch_id,credited_amount,currency,booked_at,bank_status\nBE1,B1,9.70,USD,2026-01-02T12:00:00Z,CREDITED\n"}
        with TestClient(app) as c:
            ids={}
            for kind,raw in files.items():
                f={"file":(kind+".csv",raw.encode())}
                mapping=c.post("/api/inspect",data={"kind":kind},files=f).json()["suggested"]
                response=c.post("/api/batches",data={"kind":kind,"mapping":json.dumps(mapping)},files=f)
                response.raise_for_status();ids[kind]=response.json()["id"]
            response=c.post("/api/runs",json={**ids,"policy":"strict","request_key":str(uuid.uuid4())})
            response.raise_for_status();rid=response.json()["id"];process(*claim())
            rows=c.get(f"/api/cases?run_id={rid}&q=INVALID").json()["rows"]
            gid=next(r["id"] for r in rows if r["work_key"]=="INVALID:P_BAD")
            url=f"/api/cases/{gid}/source-browser"
            first=c.get(url,params={"kind":"internal","limit":30}).json()
            second=c.get(url,params={"kind":"internal","limit":30,"offset":30}).json()
            last=c.get(url,params={"kind":"internal","limit":30,"offset":60}).json()
            assert first["total"]==second["total"]==last["total"]==76
            assert len(first["rows"])==len(second["rows"])==30 and len(last["rows"])==16
            assert not {r["id"] for r in first["rows"]}&{r["id"] for r in second["rows"]}
            assert c.get(url,params={"q":"I074"}).json()["rows"][0]["data"]["record_id"]=="I074"
            assert c.get(url,params={"q":"%"}).json()["total"]==1
            assert c.get(url,params={"kind":"processor"}).json()["total"]==1
            assert c.get(url,params={"kind":"unknown"}).status_code==422
            assert c.post(f"/api/cases/{gid}/start",json={"actor":"Alice","reason":"Inspect","version":0}).status_code==200
            original=c.get(f"/api/cases/{gid}").json()["result"]["evidence"]["records"][0]["id"]
            body={"actor":"Alice","reason":"Inspect","version":1,"target_scope":"ORDER",
                  "target_key":"INVALID:P_BAD","edits":[],"exclude_ids":[original]}
            r=c.post(f"/api/cases/{gid}/validate",json=body)
            assert r.status_code==422 and "retained source" in r.json()["detail"],r.text
            r=c.post(f"/api/cases/{gid}/validate",json={**body,"exclude_ids":[]})
            assert r.status_code==422 and "invalid-row placeholder" in r.json()["detail"],r.text
            assert c.get(f"/api/cases/{gid}").json()["case"]["version"]==1
            print("PASS source pagination, literal search, filters, and invalid-row guidance")
if __name__=="__main__":main()
