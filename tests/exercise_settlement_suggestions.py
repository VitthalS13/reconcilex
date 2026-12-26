"""Check bounded settlement suggestions and solver ambiguity on isolated databases."""
import itertools
import json
import tempfile
from pathlib import Path

from tests.db_target import configure


def check_solver():
    from recon.settlement_suggestions import solve
    pairs = list(itertools.product(("P1", "P2"), ("B1", "B2")))
    for values in itertools.product(range(1, 4), repeat=4):
        p = dict(zip(("P1", "P2"), values[:2]))
        b = dict(zip(("B1", "B2"), values[2:]))
        for mask in range(16):
            allowed = {pair for i, pair in enumerate(pairs) if mask & (1 << i)}
            solutions = []
            for amounts in itertools.product(range(4), repeat=4):
                f = dict(zip(pairs, amounts))
                if any(f[k] and k not in allowed for k in pairs):
                    continue
                if all(sum(f[x, y] for y in b) == p[x] for x in p) and all(
                        sum(f[x, y] for x in p) == b[y] for y in b):
                    solutions.append(f)
            status, links, _ = solve(p, b, allowed)
            expected = "infeasible" if not solutions else "unique" if len(solutions) == 1 else "ambiguous"
            assert status == expected, (p, b, allowed, status, expected)
            if solutions:
                actual = dict.fromkeys(pairs, 0)
                actual.update({(x, y): n for x, y, n in links})
                assert actual in solutions


def main():
    with tempfile.TemporaryDirectory(prefix="rx-suggestions-") as temp:
        configure(temp)
        check_solver()
        from fastapi.testclient import TestClient
        from sqlalchemy import func, select
        from recon.api import app
        from recon.db import engine, Allocation, SettlementReview, SettlementOwnership
        from recon.auth import allowed_roles
        assert allowed_roles("POST", "/api/settlement-links/suggest") == {"analyst", "admin"}
        root = Path(__file__).resolve().parents[1] / "fixtures" / "settlement-links"
        with TestClient(app) as client:
            batches = {}
            for kind in ("processor", "bank"):
                raw = (root / (kind + ".csv")).read_bytes()
                for ref in (b"PS1", b"PS2", b"BS1", b"BS2"):
                    raw = raw.replace(ref, b"GROUP")
                files = {"file": (kind + ".csv", raw)}
                mapping = client.post("/api/inspect", data={"kind": kind}, files=files).json()["suggested"]
                response = client.post("/api/batches", data={"kind": kind, "mapping": json.dumps(mapping)}, files=files)
                response.raise_for_status()
                batches[kind] = response.json()["id"]
            body = {"processor_batch": batches["processor"], "bank_batch": batches["bank"],
                "reference": "GROUP", "currency": "USD", "minor_units": 2}
            url = "/api/settlement-links/suggest"
            response = client.post(url, json=body)
            assert response.status_code == 200, response.text
            draft = response.json()
            assert draft["status"] == "ambiguous" and draft["matched_total"] == "125.00", draft
            mapping = {k: body[k] for k in ("processor_batch", "bank_batch", "currency", "minor_units")}
            assert client.post("/api/settlement-links/validate", json={**mapping, "links": draft["links"]}).json()["balanced"]
            pairs = [{"processor_id": x, "bank_id": y} for x,y in (("P1","B1"),("P1","B2"),("P2","B2"))]
            unique = client.post(url, json={**body, "allowed_pairs": pairs}).json()
            assert unique["status"] == "unique" and len(unique["links"]) == 3, unique
            assert client.post(url, json={**body, "allowed_pairs": []}).json()["status"] == "infeasible"
            assert client.post(url, json={**body, "allowed_pairs": pairs + pairs[:1]}).status_code == 422
            assert client.post(url, json={**body, "reference": "missing"}).status_code == 422
            assert client.post(url, json={**body, "currency": "EUR"}).status_code == 422
            assert client.post(url, json={**body, "processor_batch": batches["bank"]}).status_code == 422
            with engine.connect() as c:
                for model in (Allocation, SettlementReview, SettlementOwnership):
                    assert c.scalar(select(func.count()).select_from(model)) == 0
    print("PASS bounded suggestions, ambiguity, constraints, validation and read-only behavior")


if __name__ == "__main__":
    main()
