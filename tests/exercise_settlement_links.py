"""Exercise explicit link validation against isolated SQLite or PostgreSQL."""
import tempfile
import json
from pathlib import Path

from tests.db_target import configure


def main():
    with tempfile.TemporaryDirectory(prefix="rx-links-") as tmp:
        configure(tmp)
        from fastapi.testclient import TestClient
        from sqlalchemy import insert
        from recon.api import app
        from recon.db import Batch, SourceRow, engine, init_db
        init_db()
        with engine.begin() as conn:
            seeded_batches = {}
            for n, kind in enumerate(("processor", "bank"), 1):
                seeded_batches[kind] = conn.scalar(insert(Batch).values(kind=kind, filename=kind+".csv",
                    fingerprint=str(n)*64, mapping={}, headers=[], rows=3, invalid_rows=0, created=1)
                    .returning(Batch.id))
            def row(batch, n, data, invalid=None):
                conn.execute(insert(SourceRow).values(batch_id=batch, row_number=n, order_ref="",
                    settlement_ref="", raw=data, data=data, invalid=invalid))
            for n, rid, gross, fee, net in ((1, "P1", "102.00", "2.00", "100.00"),
                                             (2, "P2", "26.00", "1.00", "25.00")):
                row(seeded_batches["processor"], n, {"record_id": rid, "amount": gross, "fee": fee, "net_amount": net,
                    "currency": "USD", "status": "SETTLED", "event_type": "CAPTURE"})
            row(seeded_batches["bank"], 1, {"record_id": "B1", "amount": "60.00", "currency": "USD", "status": "CREDITED"})
            row(seeded_batches["bank"], 2, {"record_id": "B2", "amount": "65.00", "currency": "USD", "status": "POSTED"})
            row(seeded_batches["bank"], 3, {"record_id": "BAD", "amount": "1.00", "currency": "EUR", "status": "POSTED"})
        payload = {"processor_batch": seeded_batches["processor"], "bank_batch": seeded_batches["bank"], "currency": "USD", "minor_units": 2,
            "links": [{"processor_id": p, "bank_id": b, "amount": a} for p,b,a in
                      (("P1","B1","60.00"), ("P1","B2","40.00"), ("P2","B2","25.00"))]}
        with TestClient(app) as client:
            url = "/api/settlement-links/validate"
            response = client.post(url, json=payload)
            assert response.status_code == 200, response.text
            assert response.json()["balanced"] and len(response.json()["records"]) == 4
            assert not client.post(url, json={**payload, "links": payload["links"][:1]}).json()["balanced"]
            assert client.post(url, json={**payload, "links": payload["links"]*2}).status_code == 422
            assert client.post(url, json={**payload, "processor_batch": 2}).status_code == 422
            assert client.post(url, json={**payload, "links": [{"processor_id":"P1","bank_id":"B1","amount":"0.001"}]}).status_code == 422
            assert not client.post(url, json={**payload, "links": [{"processor_id":"P1","bank_id":"BAD","amount":"1.00"}]}).json()["balanced"]
            assert not client.post(url, json={**payload, "links": [{"processor_id":"missing","bank_id":"B1","amount":"1.00"}]}).json()["balanced"]
            assert client.post(url, json={**payload, "links": []}).status_code == 422
            fixture = Path(__file__).resolve().parents[1] / "fixtures" / "settlement-links"
            batch_ids = {}
            for kind in ("processor", "bank"):
                raw = (fixture / (kind + ".csv")).read_bytes()
                inspected = client.post("/api/inspect", data={"kind": kind},
                    files={"file": (kind + ".csv", raw, "text/csv")})
                assert inspected.status_code == 200, inspected.text
                response = client.post("/api/batches", data={"kind": kind,
                    "mapping": json.dumps(inspected.json()["suggested"])},
                    files={"file": (kind + ".csv", raw, "text/csv")})
                assert response.status_code == 200, response.text
                batch_ids[kind] = response.json()["id"]
            response = client.post(url, json={**payload, "processor_batch": batch_ids["processor"],
                "bank_batch": batch_ids["bank"], "links": json.loads((fixture / "links.json").read_text())})
            assert response.status_code == 200 and response.json()["balanced"], response.text
        print("PASS explicit settlement links, conservation, currency and invalid inputs")


if __name__ == "__main__":
    main()
