"""Exercise a running Studio against the dedicated disposable deployment database."""
import json
import os
import secrets
import time
import uuid

import httpx
from sqlalchemy import insert, select, func
from sqlalchemy.engine import make_url

from recon.auth import User, password_hash
from recon.db import URL, Batch, engine


def main():
    url = make_url(URL)
    if (os.getenv("RECON_DEPLOYMENT_SMOKE") != "1"
            or not url.drivername.startswith("postgresql")
            or url.database != "reconcilex_deploycheck"):
        raise SystemExit("Refusing to run outside the disposable deployment-check database.")
    password = secrets.token_urlsafe(32)
    encoded = password_hash(password)
    with engine.begin() as c:
        if c.scalar(select(func.count()).select_from(User)) or c.scalar(select(func.count()).select_from(Batch)):
            raise SystemExit("Deployment-check database must be empty.")
        c.execute(insert(User), [{"username": name, "role": role, "active": True, "password_hash": encoded}
                                 for name, role in (("smoke_analyst", "analyst"), ("smoke_reviewer", "reviewer"))])

    base = os.getenv("RECON_SMOKE_URL", "http://127.0.0.1:8000")
    with httpx.Client(base_url=base, timeout=30, trust_env=False) as client:
        def check(response, status=200):
            if response.status_code != status:
                raise RuntimeError(f"Unexpected HTTP {response.status_code} at {response.request.url.path}")
            return response.json()

        health = check(client.get("/api/health"))
        if health.get("service") != "reconcilex-studio" or health.get("version") != "2.7.1":
            raise RuntimeError("Unexpected Studio version.")
        check(client.get("/api/overview"), 401)

        def login(name):
            data = check(client.post("/api/auth/login", headers={"X-ReconcileX-Client": "studio"},
                                     json={"username": name, "password": password}))
            return {"X-CSRF-Token": data["csrf"]}

        csrf = login("smoke_analyst")
        check(client.post("/api/runs", json={}), 403)
        files = {
            "internal": "internal_payment_id,merchant_order_id,gross_amount,currency,occurred_at,payment_status\nI1,O1,100.00,USD,2026-01-01T10:00:00Z,CAPTURED\n",
            "processor": "processor_transaction_id,merchant_order_id,settlement_batch_id,gross_amount,currency,processor_event_time,processor_status,fee_amount,net_amount,processor_event_type\nP1,O1,B1,100.00,USD,2026-01-01T11:00:00Z,SETTLED,3.20,96.80,CAPTURE\n",
            "bank": "bank_entry_id,settlement_batch_id,credited_amount,currency,booked_at,bank_status\nBE1,B1,96.80,USD,2026-01-02T12:00:00Z,CREDITED\n",
        }
        ids = {}
        for kind, csv in files.items():
            file = {"file": (kind + ".csv", csv.encode(), "text/csv")}
            mapping = check(client.post("/api/inspect", headers=csrf, data={"kind": kind}, files=file))["suggested"]
            ids[kind] = check(client.post("/api/batches", headers=csrf, files=file,
                data={"kind": kind, "mapping": json.dumps(mapping)}))["id"]
        run = check(client.post("/api/runs", headers=csrf, json={**ids, "policy": "custom_v1",
            "request_key": str(uuid.uuid4()), "custom": {"currency": "USD", "rate": "0.029",
            "fixed": "0.30", "window_days": 3}}))
        deadline = time.monotonic() + 120
        while run["status"] in ("queued", "running") and time.monotonic() < deadline:
            time.sleep(.5)
            run = check(client.get(f"/api/runs/{run['id']}"))
        if run["status"] != "completed":
            raise RuntimeError("Worker did not complete the smoke run.")
        results = check(client.get(f"/api/runs/{run['id']}/results"))["rows"]
        if len(results) != 2 or any(r["outcome"] != "MATCHED" for r in results):
            raise RuntimeError("Unexpected reconciliation results.")
        result_id = results[0]["id"]
        decision = {"action": "approve", "actor": "smoke_reviewer", "reason": "Synthetic deployment check"}
        check(client.post(f"/api/results/{result_id}/decision", headers=csrf, json=decision), 403)
        check(client.post("/api/auth/logout", headers=csrf))
        csrf = login("smoke_reviewer")
        check(client.post(f"/api/results/{result_id}/decision", headers=csrf, json=decision))
        events = check(client.get("/api/audit?limit=100"))
        if not any(e["event"] == "result_approved" and e["actor"] == "smoke_reviewer" for e in events):
            raise RuntimeError("Approval audit event missing.")
        check(client.post("/api/auth/logout", headers=csrf))
        check(client.get("/api/overview"), 401)
    print("PASS deployed API, worker, authentication, role controls, import, review and audit")


if __name__ == "__main__":
    main()
