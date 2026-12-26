import json, tempfile, uuid
from tests.db_target import configure

def main():
    with tempfile.TemporaryDirectory(prefix="rx-grouped-") as tmp:
        configure(tmp)
        from fastapi.testclient import TestClient
        from recon.api import app
        from recon.worker import claim, process
        from tests.test_grouped import CONFIG
        files={
          "internal":b"internal_payment_id,merchant_order_id,gross_amount,currency,occurred_at,payment_status\nI1,O1,60,USD,2026-01-01T10:00:00Z,CAPTURED\nI2,O1,40,USD,2026-01-01T10:00:00Z,CAPTURED\n",
          "processor":b"processor_transaction_id,merchant_order_id,settlement_batch_id,gross_amount,currency,processor_event_time,processor_status,fee_amount,net_amount,processor_event_type\nP1,O1,B1,70,USD,2026-01-01T11:00:00Z,SETTLED,1.70,68.30,CAPTURE\nP2,O1,B1,30,USD,2026-01-01T12:00:00Z,SETTLED,0.90,29.10,CAPTURE\n",
          "bank":b"bank_entry_id,settlement_batch_id,credited_amount,currency,booked_at,bank_status\nB1E,B1,97.40,USD,2026-01-02T10:00:00Z,CREDITED\n"}
        with TestClient(app) as c:
            ids={}
            for kind,data in files.items():
                f={"file":("test.csv",data)}
                mapping=c.post("/api/inspect",data={"kind":kind},files=f).json()["suggested"]
                r=c.post("/api/batches",data={"kind":kind,"mapping":json.dumps(mapping)},files=f)
                r.raise_for_status()
                ids[kind]=r.json()["id"]
            body={**ids,"policy":"grouped_v1","custom":CONFIG,"request_key":str(uuid.uuid4())}
            assert c.post("/api/runs",json={**body,"auto_approve":True,"auto_actor":"A",
                "confirm_auto_approval":True}).status_code==422
            r=c.post("/api/runs",json=body);r.raise_for_status();rid=r.json()["id"]
            process(*claim())
            result=c.get(f"/api/runs/{rid}/results?scope=ORDER").json()["rows"][0]
            assert result["evidence"]["group_review_required"]
            gid=result["id"]
            decision={"action":"approve","actor":"Reviewer","reason":"Verified group against statement"}
            assert c.post(f"/api/results/{gid}/decision",json=decision).status_code==422
            r=c.post(f"/api/results/{gid}/decision",json={**decision,"confirm_group":True})
            assert r.status_code==200,r.text
            assert c.post(f"/api/results/{gid}/decision",json={**decision,"confirm_group":True}).status_code==409
            assert c.post(f"/api/runs/{rid}/auto-approval",json={"actor":"A","reason":"test","confirm":True}).status_code==422
            print("PASS grouped API, manual confirmation, allocation and auto-approval block")

if __name__=="__main__":
    main()
