"""Exercise comparison API against an isolated SQLite or PostgreSQL database."""
import csv
import io
import json
import subprocess
import sys
import tempfile

from tests.db_target import configure


def main():
    with tempfile.TemporaryDirectory(prefix="rx-compare-") as tmp:
        configure(tmp)
        from fastapi.testclient import TestClient
        from sqlalchemy import insert
        from recon.api import app
        from recon.db import Result, Run, engine, init_db
        init_db()
        with engine.begin() as conn:
            for rid in (1, 2):
                conn.execute(insert(Run).values(id=rid, request_key=f"compare-{rid}",
                    batches={"internal": 1, "processor": 2, "bank": 3}, policy="strict",
                    config={}, rules_version="test", status="completed", created=1))
                conn.execute(insert(Result).values(run_id=rid, ordinal=0, scope="ORDER",
                    work_key="O1", status="pending", outcome="MATCHED",
                    reason_code="R", evidence={"currency": "USD", "difference": f"{rid}.00"}))
        with TestClient(app) as client:
            response = client.get("/api/run-comparisons", params={"left": 1, "right": 2})
            assert response.status_code == 200, response.text
            data = response.json()
            assert data["counts"] == {"changed": 1}
            assert data["rows"][0]["right"]["difference"] == "2.00"
            assert data["impact"]["scopes"][0]["still_matched"] == 1
            assert data["impact"]["outcome_transitions"] == []
            assert client.get("/api/run-comparisons?left=1&right=2&scope=BAD").status_code == 422
            assert client.get("/api/run-comparisons?left=1&right=1").status_code == 422
            assert client.get("/api/run-comparisons?left=1&right=99").status_code == 404
            response = client.get("/api/run-comparisons/export?left=1&right=2")
            assert response.status_code == 200, response.text
            assert "attachment" in response.headers["content-disposition"]
            rows = list(csv.DictReader(io.StringIO(response.text)))
            assert len(rows) == 1 and rows[0]["change"] == "changed"
            assert rows[0]["right_difference"] == "2.00"
            assert client.get("/api/run-comparisons/export?left=1&right=1").status_code == 422
            assert client.get("/api/run-comparisons/export?left=1&right=99").status_code == 404
            assert client.get("/api/run-comparisons/export?left=1&right=2&scope=BAD").status_code == 422
            with engine.begin() as conn:
                conn.execute(insert(Result).values(run_id=1, ordinal=1, scope="ORDER",
                    work_key="=1+1", status="pending", outcome="MATCHED",
                    reason_code="@test", evidence={"currency": "USD", "difference": "-1.25"}))
            response = client.get("/api/run-comparisons/export?left=1&right=2")
            rows = list(csv.DictReader(io.StringIO(response.text)))
            injected = next(r for r in rows if r["work_key"] == "'=1+1")
            assert injected["left_reason_code"] == "'@test"
            assert injected["left_difference"] == "-1.25"
            assert injected["right_outcome"] == ""
            assert len(list(csv.DictReader(io.StringIO(client.get(
                "/api/run-comparisons/export?left=1&right=2&scope=SETTLEMENT").text)))) == 0
            with engine.begin() as conn:
                conn.execute(insert(Result).values(run_id=2, ordinal=1, scope="SETTLEMENT",
                    work_key="B1", status="pending", outcome="UNVERIFIED",
                    reason_code="TEST", evidence={}))
            impact = client.get("/api/run-comparisons?left=1&right=2").json()["impact"]
            scopes = {s["scope"]: s for s in impact["scopes"]}
            assert scopes["ORDER"]["removed"] == 1
            assert scopes["SETTLEMENT"]["added"] == 1
            assert any(t["from"] is None and t["to"] == "UNVERIFIED"
                       for t in impact["outcome_transitions"])
            gate_url = "/api/run-comparisons/gate?left=1&right=2&max_no_longer_matched=0&max_removed="
            assert client.get(gate_url + "0").json()["passed"] is False
            assert client.get(gate_url + "1").json()["passed"] is True
            assert client.get(gate_url + "-1").status_code == 422
            assert client.get(gate_url + "0&scope=BAD").status_code == 422
            assert client.get(gate_url + "0&scope=SETTLEMENT").json()["passed"] is True
            cli = [sys.executable, "-m", "tools.policy_gate", "--left", "1", "--right", "2",
                   "--max-no-longer-matched", "0", "--max-removed"]
            failed = subprocess.run(cli + ["0"], capture_output=True, text=True, timeout=20)
            assert failed.returncode == 1 and not json.loads(failed.stdout)["passed"]
            passed = subprocess.run(cli + ["1"], capture_output=True, text=True, timeout=20)
            assert passed.returncode == 0 and json.loads(passed.stdout)["passed"]
            invalid = subprocess.run([sys.executable, "-m", "tools.policy_gate",
                "--left", "1", "--right", "1", "--max-no-longer-matched", "0", "--max-removed", "0"],
                capture_output=True, text=True, timeout=20)
            assert invalid.returncode == 2


        print("PASS comparison API, CSV export, formula escaping and validation")


if __name__ == "__main__":
    main()
