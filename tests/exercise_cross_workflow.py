"""Exercise shared settlement ownership on isolated SQLite or PostgreSQL."""
import json
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor
from tests.db_target import configure


def main():
    with tempfile.TemporaryDirectory(prefix="rx-ownership-") as tmp:
        configure(tmp)
        from fastapi.testclient import TestClient
        from sqlalchemy import select, insert, delete
        from recon.api import app
        from recon.db import engine, Allocation, SettlementOwnership, SettlementClaim, SourceRow, Batch
        from recon.worker import claim, process
        from recon.auto_approval import claim_job, process_job
        files = {
            "internal": b"internal_payment_id,merchant_order_id,gross_amount,currency,occurred_at,payment_status\nI1,O1,100.00,USD,2026-01-01T10:00:00Z,CAPTURED\n",
            "processor": b"processor_transaction_id,merchant_order_id,settlement_batch_id,gross_amount,currency,processor_event_time,processor_status,fee_amount,net_amount,processor_event_type\nP1,O1,B1,100.00,USD,2026-01-01T11:00:00Z,SETTLED,3.20,96.80,CAPTURE\n",
            "bank": b"bank_entry_id,settlement_batch_id,credited_amount,currency,booked_at,bank_status\nBENTRY1,B1,96.80,USD,2026-01-02T12:00:00Z,CREDITED\n",
        }
        with TestClient(app) as client:
            batches = {}
            for kind, raw in files.items():
                file = {"file": (kind + ".csv", raw)}
                mapping = client.post("/api/inspect", data={"kind": kind}, files=file).json()["suggested"]
                response = client.post("/api/batches", data={"kind": kind, "mapping": json.dumps(mapping)}, files=file)
                response.raise_for_status()
                batches[kind] = response.json()["id"]

            def run():
                body = {**batches, "policy": "custom_v1", "custom": {
                    "currency": "USD", "rate": "0.029", "fixed": "0.30", "window_days": 3},
                    "request_key": str(uuid.uuid4())}
                response = client.post("/api/runs", json=body)
                response.raise_for_status()
                rid = response.json()["id"]
                job = claim()
                assert job and job[0] == rid
                process(*job)
                def result(scope):
                    return client.get(f"/api/runs/{rid}/results", params={"scope": scope}).json()["rows"][0]["id"]
                return rid, result("ORDER"), result("SETTLEMENT")

            mapping = {"processor_batch": batches["processor"], "bank_batch": batches["bank"],
                "currency": "USD", "minor_units": 2, "links": [
                    {"processor_id": "P1", "bank_id": "BENTRY1", "amount": "96.80"}]}
            path = "/api/settlement-reviews"
            def propose():
                response = client.post(path, json={"actor": "analyst", "reason": "Bank evidence",
                    "request_key": str(uuid.uuid4()), "mapping": mapping})
                response.raise_for_status()
                return response.json()["id"]
            def review(rid, action, version):
                return client.post(f"{path}/{rid}/decision", json={"actor": "reviewer",
                    "reason": "Verified bank evidence", "action": action, "version": version})
            def approve(gid):
                return client.post(f"/api/results/{gid}/decision", json={"actor": "reviewer",
                    "reason": "Verified source evidence", "action": "approve"})

            rid, order, settlement = run()
            proposal = propose()
            assert review(proposal, "approve", 0).status_code == 200
            assert approve(settlement).status_code == 409
            assert approve(order).status_code == 200  # ORDER uses a separate scope.
            rid2, _, settlement2 = run()
            preview = client.get(f"/api/runs/{rid2}/auto-approval/preview").json()
            assert preview["counts"]["source_already_allocated"] >= 1, preview
            response = client.post(f"/api/runs/{rid2}/auto-approval",
                json={"actor": "reviewer", "reason": "Test", "confirm": True})
            response.raise_for_status()
            job = claim_job()
            assert job
            process_job(*job)
            items = client.get(f"/api/auto-approval-jobs/{job[0]}/items").json()["rows"]
            assert any(i["result_id"] == settlement2 and i["reason"] == "source_already_allocated" for i in items), items
            assert review(proposal, "revoke", 1).status_code == 200
            assert approve(settlement).status_code == 200
            assert review(propose(), "approve", 0).status_code == 409
            assert client.get(path + "/overlaps").json() == []

            # Simulate an overlap that predates shared ownership.
            legacy = propose()
            with engine.begin() as c:
                c.execute(insert(SettlementClaim).values(kind="processor", external_id="P1", review_id=legacy))
            overlaps = client.get(path + "/overlaps").json()
            assert len(overlaps) == 1 and overlaps[0]["review_id"] == legacy, overlaps
            with engine.begin() as c:
                c.execute(delete(SettlementClaim).where(SettlementClaim.review_id == legacy))

            # Release test ownership by using a distinct source set for the race.
            files2 = {k: v.replace(b"I1", b"I2").replace(b"O1", b"O2").replace(b"P1", b"P2")
                .replace(b"B1", b"B2").replace(b"BENTRY1", b"BENTRY2") for k,v in files.items()}
            for kind, raw in files2.items():
                file = {"file": (kind + ".csv", raw)}
                m = client.post("/api/inspect", data={"kind": kind}, files=file).json()["suggested"]
                response = client.post("/api/batches", data={"kind": kind, "mapping": json.dumps(m)}, files=file)
                response.raise_for_status()
                batches[kind] = response.json()["id"]
            mapping.update(processor_batch=batches["processor"], bank_batch=batches["bank"],
                links=[{"processor_id": "P2", "bank_id": "BENTRY2", "amount": "96.80"}])
            _, _, race_result = run()
            race_review = propose()
            def competing(which):
                with TestClient(app) as other:
                    if which == "review":
                        return other.post(f"{path}/{race_review}/decision", json={"actor": "reviewer",
                            "reason": "Evidence", "action": "approve", "version": 0}).status_code
                    return other.post(f"/api/results/{race_result}/decision", json={"actor": "reviewer",
                        "reason": "Evidence", "action": "approve"}).status_code
            with ThreadPoolExecutor(max_workers=2) as pool:
                codes = list(pool.map(competing, ["review", "result"]))
            assert sorted(codes) == [200, 409], codes
            with engine.connect() as c:
                assert len(c.execute(select(SettlementOwnership)).all()) == 4

            # A corrected settlement case must also respect register ownership.
            files3 = {k: v.replace(b"I1", b"I3").replace(b"O1", b"O3").replace(b"P1", b"P3")
                .replace(b"B1", b"B3").replace(b"BENTRY1", b"BENTRY3") for k,v in files.items()}
            def upload(kind, raw):
                file = {"file": (kind + ".csv", raw)}
                m = client.post("/api/inspect", data={"kind": kind}, files=file).json()["suggested"]
                response = client.post("/api/batches", data={"kind": kind, "mapping": json.dumps(m)}, files=file)
                response.raise_for_status()
                return response.json()["id"]
            for kind, raw in files3.items():
                batches[kind] = upload(kind, raw.replace(b"96.80", b"95.80") if kind == "bank" else raw)
            corrected_bank = upload("bank", files3["bank"])
            mapping.update(processor_batch=batches["processor"], bank_batch=corrected_bank,
                links=[{"processor_id": "P3", "bank_id": "BENTRY3", "amount": "96.80"}])
            rid3, _, case_id = run()
            detail = client.get(f"/api/cases/{case_id}").json()
            bank_id = next(r["id"] for r in detail["result"]["evidence"]["records"] if r["kind"] == "bank")
            def case_action(action, version, actor="analyst", **extra):
                return client.post(f"/api/cases/{case_id}/{action}", json={"actor": actor,
                    "reason": "Verified statement", "version": version, **extra})
            assert case_action("start", 0).status_code == 200
            assert case_action("propose", 1, target_scope="SETTLEMENT", target_key="B3",
                edits=[{"source_row_id": bank_id, "field": "amount", "value": "96.80"}],
                exclude_ids=[]).status_code == 200
            review_id = propose()
            assert review(review_id, "approve", 0).status_code == 200
            assert case_action("approve", 2, "reviewer").status_code == 409
            assert review(review_id, "revoke", 1).status_code == 200
            assert case_action("approve", 2, "reviewer").status_code == 200
            assert review(propose(), "approve", 0).status_code == 409
            assert case_action("reopen", 3, "analyst").status_code == 200
            assert review(propose(), "approve", 0).status_code == 200
    print("PASS cross-workflow claims, automatic skips, historical overlaps and concurrent approvals")


if __name__ == "__main__":
    main()
