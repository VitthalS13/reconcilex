"""Exercise required authentication against an isolated SQLite or PostgreSQL database."""
import json
import os
import tempfile
import time
import uuid
from tests.db_target import configure

def main():
    with tempfile.TemporaryDirectory(prefix="rx-auth-") as tmp:
        configure(tmp)
        os.environ["RECON_AUTH_MODE"] = "required"
        from fastapi.testclient import TestClient
        from sqlalchemy import insert, select, update, delete
        from recon.api import app
        from recon.auth import User, Session, Attempt, password_hash, token_hash, COOKIE
        from recon.db import engine, init_db, Audit
        from recon.worker import claim, process
        init_db()
        password = "test-only-long-password"
        encoded = password_hash(password)
        with engine.begin() as c:
            c.execute(insert(User), [{"username":n,"role":r,"password_hash":encoded,"active":True}
                for n,r in [("alice","analyst"),("bob","reviewer"),("carol","admin"),("dave","viewer")]])
        with TestClient(app) as client:
            assert client.get("/api/health").status_code == 200
            for path in ("/api/overview","/api/batches","/api/runs","/api/cases","/api/audit",
                         "/api/auth/session","/api/runs/1/export"):
                assert client.get(path).status_code == 401, path
            assert client.post("/api/auth/login",json={"username":"alice","password":password}).status_code == 403
            assert client.post("/api/auth/login",headers={"X-ReconcileX-Client":"studio",
                "Origin":"https://evil.example"},json={"username":"alice","password":password}).status_code == 403
            assert client.get("/api/overview",headers={"Host":"evil.example"}).status_code == 400
        clients = {}
        csrf = {}
        def signin(name):
            cl = TestClient(app)
            res = cl.post("/api/auth/login",headers={"X-ReconcileX-Client":"studio"},
                          json={"username":name,"password":password})
            assert res.status_code == 200, res.text
            cookie = res.headers["set-cookie"].lower()
            assert "httponly" in cookie and "samesite=strict" in cookie
            csrf[name] = {"X-CSRF-Token":res.json()["csrf"]}
            clients[name] = cl
            return cl
        for name in ("alice","bob","carol","dave"): signin(name)
        alice, bob, carol, dave = (clients[n] for n in ("alice","bob","carol","dave"))
        assert alice.get("/api/auth/session").json()["user"] == {"username":"alice","role":"analyst"}
        assert dave.get("/api/overview").status_code == 200
        assert alice.post("/api/runs",json={}).status_code == 403
        assert dave.post("/api/runs",headers=csrf["dave"],json={}).status_code == 403
        assert bob.post("/api/batches",headers=csrf["bob"]).status_code == 403
        review_path="/api/settlement-reviews"
        assert alice.post(review_path,headers=csrf["alice"],json={}).status_code == 422
        assert bob.post(review_path,headers=csrf["bob"],json={}).status_code == 403
        assert dave.post(review_path,headers=csrf["dave"],json={}).status_code == 403
        assert alice.post(review_path+"/1/decision",headers=csrf["alice"],json={}).status_code == 403
        assert bob.post(review_path+"/1/decision",headers=csrf["bob"],json={}).status_code == 422
        link_path="/api/settlement-links/validate"
        assert alice.post(link_path,headers=csrf["alice"],json={}).status_code == 422
        assert bob.post(link_path,headers=csrf["bob"],json={}).status_code == 403
        assert dave.post(link_path,headers=csrf["dave"],json={}).status_code == 403
        assert alice.post("/api/runs",headers={**csrf["alice"],"Origin":"https://evil.example"},json={}).status_code == 403
        files={
          "internal":b"internal_payment_id,merchant_order_id,gross_amount,currency,occurred_at,payment_status\nI1,O1,101,USD,2026-01-01T10:00:00Z,CAPTURED\n",
          "processor":b"processor_transaction_id,merchant_order_id,settlement_batch_id,gross_amount,currency,processor_event_time,processor_status,fee_amount,net_amount,processor_event_type\nP1,O1,B1,100,USD,2026-01-01T11:00:00Z,SETTLED,3.20,96.80,CAPTURE\n",
          "bank":b"bank_entry_id,settlement_batch_id,credited_amount,currency,booked_at,bank_status\nBENTRY1,B1,96.80,USD,2026-01-02T12:00:00Z,CREDITED\n"}
        ids={}
        for kind,data in files.items():
            f={"file":(kind+".csv",data)}
            mapping=alice.post("/api/inspect",headers=csrf["alice"],data={"kind":kind},files=f).json()["suggested"]
            r=alice.post("/api/batches",headers=csrf["alice"],data={"kind":kind,"mapping":json.dumps(mapping)},files=f)
            assert r.status_code == 200, r.text
            ids[kind]=r.json()["id"]
        mapping={"processor_batch":ids["processor"],"bank_batch":ids["bank"],"currency":"USD",
                 "minor_units":2,"links":[{"processor_id":"P1","bank_id":"BENTRY1","amount":"96.80"}]}
        submission={"actor":"alice","reason":"Checked source evidence","request_key":str(uuid.uuid4()),
                    "mapping":mapping}
        assert alice.post(review_path,headers=csrf["alice"],json={**submission,"actor":"carol"}).status_code == 403
        assert alice.post(review_path,json=submission).status_code == 403
        submitted=alice.post(review_path,headers=csrf["alice"],json=submission)
        assert submitted.status_code == 200, submitted.text
        review_id=submitted.json()["id"]
        decision={"actor":"bob","reason":"Verified source evidence","action":"approve","version":0}
        assert bob.post(f"{review_path}/{review_id}/decision",headers=csrf["bob"],
                        json={**decision,"actor":"alice"}).status_code == 403
        assert bob.post(f"{review_path}/{review_id}/decision",headers=csrf["bob"],json=decision).status_code == 200
        body={**ids,"policy":"custom_v1","request_key":str(uuid.uuid4()),
              "custom":{"currency":"USD","rate":"0.029","fixed":"0.30","window_days":3}}
        assert alice.post("/api/runs",headers=csrf["alice"],json={**body,"auto_approve":True,
            "auto_actor":"alice","confirm_auto_approval":True}).status_code == 403
        r=alice.post("/api/runs",headers=csrf["alice"],json=body)
        assert r.status_code == 200, r.text
        rid=r.json()["id"]
        process(*claim())
        gid=alice.get(f"/api/cases?run_id={rid}").json()["rows"][0]["id"]
        action={"actor":"bob","reason":"Evidence checked","version":0}
        assert alice.post(f"/api/cases/{gid}/start",headers=csrf["alice"],json=action).status_code == 403
        assert bob.post(f"/api/cases/{gid}/start",headers=csrf["bob"],json=action).status_code == 403
        action["actor"]="alice"
        assert alice.post(f"/api/cases/{gid}/start",headers=csrf["alice"],json=action).status_code == 200
        records=alice.get(f"/api/cases/{gid}").json()["result"]["evidence"]["records"]
        iid=next(r["id"] for r in records if r["kind"]=="internal")
        proposal={**action,"version":1,"target_scope":"ORDER","target_key":"O1",
                  "edits":[{"source_row_id":iid,"field":"amount","value":"100"}]}
        assert alice.post(f"/api/cases/{gid}/propose",headers=csrf["alice"],json=proposal).status_code == 200
        assert alice.post(f"/api/cases/{gid}/approve",headers=csrf["alice"],
                          json={**action,"version":2}).status_code == 403
        assert carol.post(f"/api/cases/{gid}/approve",headers=csrf["carol"],
                          json={**action,"actor":"carol","version":2}).status_code == 200
        events=carol.get("/api/audit?limit=200").json()
        assert any(e["event"]=="case_resolved" and e["actor"]=="carol" for e in events)
        assert any(e["event"]=="batch_imported" and e["actor"]=="alice" for e in events)
        assert alice.post("/api/auth/logout",headers=csrf["alice"]).status_code == 200
        assert alice.get("/api/overview").status_code == 401
        with engine.begin() as c:
            c.execute(update(User).where(User.username=="bob").values(active=False))
            c.execute(update(Session).where(Session.username=="dave").values(expires=time.time()-1))
        assert bob.get("/api/overview").status_code == 401
        assert dave.get("/api/overview").status_code == 401
        for _ in range(5):
            assert client.post("/api/auth/login",headers={"X-ReconcileX-Client":"studio"},
                json={"username":"alice","password":"incorrect"}).status_code == 401
        assert client.post("/api/auth/login",headers={"X-ReconcileX-Client":"studio"},
            json={"username":"alice","password":password}).status_code == 429
        # A limited IP must not create a row for every supplied username.
        from recon.auth import login_check, cleanup_attempts
        now = time.time()
        ip_key = token_hash("ip:limited-test")
        with engine.begin() as c:
            c.execute(insert(Attempt).values(key=ip_key, count=20, until=now+300))
            before = len(c.execute(select(Attempt.key)).all())
        for i in range(10):
            assert login_check("unknown"+str(i), "incorrect", "limited-test", None) == (None, True)
        with engine.connect() as c:
            assert len(c.execute(select(Attempt.key)).all()) == before
        expired_keys = [token_hash("expired:"+str(i)) for i in range(125)]
        with engine.begin() as c:
            c.execute(insert(Attempt), [{"key":key,"count":1,"until":now-1} for key in expired_keys])
        cleanup_attempts(now)
        with engine.connect() as c:
            remaining = len(c.execute(select(Attempt.key).where(Attempt.key.in_(expired_keys))).all())
            assert 25 <= remaining < 125, remaining
        cleanup_attempts(now)
        with engine.connect() as c:
            assert not c.execute(select(Attempt.key).where(Attempt.key.in_(expired_keys))).all()
        # Concurrent attempts from distinct addresses must respect the account limit.
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=8) as pool:
            attempts = list(pool.map(
                lambda i: login_check("concurrent-user", "incorrect", "address-"+str(i), None),
                range(8)))
        assert sum(limited for _, limited in attempts) == 3, attempts
        with engine.connect() as c:
            assert c.scalar(select(User.password_hash).where(User.username=="alice")) != password
            assert all(len(r[0])==64 for r in c.execute(select(Session.token_hash)))
    print("PASS authentication, role isolation, CSRF, identity, review, revocation and throttling")

if __name__ == "__main__":
    main()
