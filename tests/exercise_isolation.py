"""Small isolated checks for batch identity, policy validation and approval races."""
import os, json, tempfile, uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

def main():
    with tempfile.TemporaryDirectory(prefix="recon-isolation-") as temp:
        from tests.db_target import configure
        configure(temp)
        from fastapi.testclient import TestClient
        from recon.api import app
        from recon.worker import claim, process
        with TestClient(app) as c:
            files={
              "internal":b"internal_payment_id,merchant_order_id,gross_amount,currency,occurred_at,payment_status\nI1,O1,100.00,USD,2026-01-01T10:00:00Z,CAPTURED\n",
              "processor":b"processor_transaction_id,merchant_order_id,settlement_batch_id,gross_amount,currency,processor_event_time,processor_status,fee_amount,net_amount,processor_event_type\nP1,O1,B1,100.00,USD,2026-01-01T11:00:00Z,SETTLED,3.20,96.80,CAPTURE\n",
              "bank":b"bank_entry_id,settlement_batch_id,credited_amount,currency,booked_at,bank_status\nBENTRY1,B1,96.80,USD,2026-01-02T12:00:00Z,CREDITED\n"}
            def upload(kind,data):
                mapping=c.post("/api/inspect",data={"kind":kind},files={"file":("test.csv",data)}).json()["suggested"]
                r=c.post("/api/batches",data={"kind":kind,"mapping":json.dumps(mapping)},
                         files={"file":("test.csv",data)})
                r.raise_for_status();return r.json()["id"]
            ids={k:upload(k,v) for k,v in files.items()}
            other=upload("internal",files["internal"].replace(b"100.00",b"101.00"))
            assert other!=ids["internal"]
            alternate=upload("internal",files["internal"].replace(b"I1,O1",b"I2,O1"))
            def queue(batches,policy="custom_v1"):
                body={**batches,"policy":policy,"request_key":str(uuid.uuid4())}
                if policy=="custom_v1":
                    body["custom"]={"currency":"USD","rate":"0.029","fixed":"0.30","window_days":3}
                r=c.post("/api/runs",json=body);r.raise_for_status();rid=r.json()["id"]
                job=claim();assert job and job[0]==rid
                process(*job)
                assert c.get(f"/api/runs/{rid}").json()["status"]=="completed"
                return rid
            first=queue(ids)
            second=queue({**ids,"internal":other})
            a=c.get(f"/api/runs/{first}/results?scope=ORDER").json()["rows"][0]
            b=c.get(f"/api/runs/{second}/results?scope=ORDER").json()["rows"][0]
            assert a["outcome"]=="MATCHED" and b["outcome"]=="AMOUNT_MISMATCH"
            strict=queue(ids,"strict")
            assert c.get(f"/api/runs/{strict}/results?scope=ORDER").json()["rows"][0]["outcome"]=="UNVERIFIED"
            duplicate=queue({**ids,"internal":alternate})
            d=c.get(f"/api/runs/{duplicate}/results?scope=ORDER").json()["rows"][0]
            body={"action":"approve","actor":"test","reason":"test"}
            with ThreadPoolExecutor(max_workers=2) as pool:
                codes=list(pool.map(lambda gid:c.post(f"/api/results/{gid}/decision",json=body).status_code,
                                    [a["id"],d["id"]]))
            assert sorted(codes)==[200,409],codes
            settlement=c.get(f"/api/runs/{first}/results?scope=SETTLEMENT").json()["rows"][0]
            assert c.post(f"/api/results/{settlement['id']}/decision",json=body).status_code==200
            assert c.post("/api/runs",json={**ids,"policy":"reconriver_mixed_v1",
                "request_key":str(uuid.uuid4())}).status_code==422
            print("PASS batch isolation, strict/custom policies and concurrent allocation protection")

if __name__=="__main__": main()
