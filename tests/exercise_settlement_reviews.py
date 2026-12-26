"""Exercise the settlement review register on isolated SQLite or PostgreSQL."""
import tempfile
from concurrent.futures import ThreadPoolExecutor
from tests.db_target import configure


def main():
    with tempfile.TemporaryDirectory(prefix="rx-review-") as tmp:
        configure(tmp)
        from fastapi.testclient import TestClient
        from sqlalchemy import insert, select, update
        from recon.api import app
        from recon.db import Batch, SourceRow, SettlementClaim, Audit, engine, init_db
        init_db()
        with engine.begin() as c:
            ids = {}
            for kind in ("processor", "bank"):
                ids[kind] = c.scalar(insert(Batch).values(kind=kind, filename=kind+".csv",
                    fingerprint=kind.ljust(64, "0"), mapping={}, headers=[], rows=2,
                    invalid_rows=0, created=1).returning(Batch.id))
            def row(kind, number, data):
                return c.scalar(insert(SourceRow).values(batch_id=ids[kind], row_number=number,
                    order_ref="", settlement_ref="", raw=data, data=data).returning(SourceRow.id))
            p1 = row("processor", 1, dict(record_id="P1", amount="102.00", fee="2.00",
                net_amount="100.00", currency="USD", status="SETTLED", event_type="CAPTURE"))
            row("processor", 2, dict(record_id="P2", amount="26.00", fee="1.00",
                net_amount="25.00", currency="USD", status="SETTLED", event_type="CAPTURE"))
            row("bank", 1, dict(record_id="B1", amount="60.00", currency="USD", status="CREDITED"))
            row("bank", 2, dict(record_id="B2", amount="65.00", currency="USD", status="POSTED"))
        mapping = dict(processor_batch=ids["processor"], bank_batch=ids["bank"], currency="USD",
            minor_units=2, links=[dict(processor_id=p, bank_id=b, amount=a) for p,b,a in
            (("P1","B1","60.00"), ("P1","B2","40.00"), ("P2","B2","25.00"))])
        path = "/api/settlement-reviews"
        with TestClient(app) as client:
            def proposal(key, actor="analyst", m=None):
                return client.post(path, json=dict(actor=actor, reason="Evidence batch 42",
                    request_key=key, mapping=m or mapping))
            def decision(rid, action, version, actor="reviewer"):
                return client.post(f"{path}/{rid}/decision", json=dict(actor=actor, action=action,
                    version=version, reason="Reviewed evidence batch 42"))
            bad = {**mapping, "links":mapping["links"][:1]}
            assert proposal("bad-request", m=bad).status_code == 422
            first = proposal("request-one").json()
            rid = first["id"]
            assert first["state"] == "pending" and first["version"] == 0
            assert proposal("request-one").json()["id"] == rid
            assert proposal("request-one", m=bad).status_code == 409
            assert decision(rid, "approve", 0, "analyst").status_code == 409
            assert decision(rid, "approve", 1).status_code == 409
            other = proposal("request-two", actor="another").json()["id"]
            # Competing proposals cannot claim the same external source IDs.
            def approve(target):
                with TestClient(app) as cl:
                    return cl.post(f"{path}/{target}/decision", json=dict(actor="reviewer",
                        action="approve", version=0, reason="Verified")).status_code
            with ThreadPoolExecutor(max_workers=2) as pool:
                outcomes = list(pool.map(approve, [rid, other]))
            assert sorted(outcomes) == [200, 409], outcomes
            winner, loser = (rid, other) if outcomes[0] == 200 else (other, rid)
            assert decision(winner, "approve", 0).status_code == 409
            with engine.connect() as c:
                assert len(c.execute(select(SettlementClaim)).all()) == 4
            assert decision(winner, "revoke", 1).status_code == 200
            assert decision(loser, "approve", 0).status_code == 200
            assert decision(winner, "revoke", 2).status_code == 409
            rejected = proposal("request-three").json()["id"]
            assert decision(rejected, "reject", 0).json()["state"] == "rejected"
            assert decision(rejected, "approve", 1).status_code == 409
            stale = proposal("request-four").json()["id"]
            with engine.begin() as c:
                c.execute(update(SourceRow).where(SourceRow.id == p1).values(invalid="changed"))
            assert decision(stale, "approve", 0).status_code == 409
            assert client.get(path).status_code == 200
            assert "mapping" not in client.get(path).json()[0]
            detail = client.get(f"{path}/{rid}")
            assert detail.status_code == 200 and detail.json()["history"][0]["event"] == "settlement_links_proposed"
            with engine.connect() as c:
                events = c.execute(select(Audit.event).where(Audit.event.like("settlement_links_%"))).scalars().all()
                assert events.count("settlement_links_approved") == 2
                assert events.count("settlement_links_revoked") == 1
                assert events.count("settlement_links_rejected") == 1
    print("PASS settlement review lifecycle, idempotency, conflicts, concurrency and audit")


if __name__ == "__main__":
    main()
