import unittest
import subprocess
import sys

from fastapi import HTTPException
from sqlalchemy import create_engine, insert, update

from recon.comparison import compare_runs
from recon.policy_gate import evaluate_gate
from recon.db import Base, Result, Run


class ComparisonTest(unittest.TestCase):
    def test_api(self):
        subprocess.run([sys.executable, "-m", "tests.exercise_comparison"], check=True, timeout=60)

    def setUp(self):
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(self.engine)
        self.conn = self.engine.connect()
        for rid, batches, status in [(1, {"internal": 1, "processor": 2, "bank": 3}, "completed"),
                                     (2, {"internal": 1, "processor": 2, "bank": 3}, "completed"),
                                     (3, {"internal": 4}, "completed"),
                                     (4, {"internal": 1, "processor": 2, "bank": 3}, "queued")]:
            self.conn.execute(insert(Run).values(id=rid, request_key=str(rid), batches=batches,
                policy="strict", config={}, rules_version="test", status=status, created=1))
        def result(run, ordinal, key, outcome="MATCHED", evidence=None, scope="ORDER", status="pending"):
            self.conn.execute(insert(Result).values(run_id=run, ordinal=ordinal, scope=scope,
                work_key=key, outcome=outcome, reason_code="R", status=status, evidence=evidence or {}))
        result(1, 1, "same")
        result(2, 1, "same", status="approved")
        result(1, 2, "amount", evidence={"currency": "USD", "difference": "0.00"})
        result(2, 2, "amount", evidence={"currency": "USD", "difference": "1.00"})
        result(1, 3, "removed")
        result(2, 3, "added", scope="SETTLEMENT")
        result(1, 4, "group")
        result(2, 4, "group", evidence={"group_review_required": True})

    def tearDown(self):
        self.conn.close()
        self.engine.dispose()

    def test_differences_pagination_and_scope(self):
        data = compare_runs(self.conn, 1, 2, limit=2)
        self.assertEqual(data["counts"], {"added": 1, "removed": 1, "changed": 2, "unchanged": 1})
        self.assertEqual(data["total"], 4)
        self.assertEqual([r["work_key"] for r in data["rows"]], ["amount", "group"])
        self.assertEqual(data["rows"][0]["right"]["difference"], "1.00")
        rest = compare_runs(self.conn, 1, 2, offset=2)
        self.assertEqual([r["change"] for r in rest["rows"]], ["removed", "added"])
        self.assertIsNone(rest["rows"][0]["right"])
        self.assertEqual(compare_runs(self.conn, 1, 2, scope="SETTLEMENT")["total"], 1)
        all_rows = compare_runs(self.conn, 1, 2, changed_only=False)
        self.assertEqual(all_rows["total"], 5)
        self.assertEqual(next(r for r in all_rows["rows"] if r["work_key"] == "same")["change"], "unchanged")

    def test_policy_impact(self):
        self.conn.execute(update(Result).where(Result.run_id == 2, Result.work_key == "amount")
                          .values(outcome="AMOUNT_MISMATCH"))
        self.conn.execute(update(Result).where(Result.run_id == 1, Result.work_key == "group")
                          .values(outcome="UNVERIFIED"))
        impact = compare_runs(self.conn, 1, 2, limit=1)["impact"]
        scopes = {s["scope"]: s for s in impact["scopes"]}
        self.assertEqual(scopes["ORDER"], {"scope": "ORDER", "total": 4, "added": 0,
            "removed": 1, "newly_matched": 1, "no_longer_matched": 1,
            "still_matched": 1, "still_unmatched": 0})
        self.assertEqual(scopes["SETTLEMENT"]["added"], 1)
        transitions = {(t["scope"], t["from"], t["to"]): t["count"]
                       for t in impact["outcome_transitions"]}
        self.assertEqual(transitions[("ORDER", "MATCHED", "AMOUNT_MISMATCH")], 1)
        self.assertEqual(compare_runs(self.conn, 1, 2, changed_only=False)["impact"], impact)
        self.assertEqual(len(compare_runs(self.conn, 1, 2, scope="SETTLEMENT")["impact"]["scopes"]), 1)

    def test_gate_limits_and_empty_scope(self):
        self.conn.execute(update(Result).where(Result.run_id == 2, Result.work_key == "amount")
                          .values(outcome="AMOUNT_MISMATCH"))
        strict = evaluate_gate(self.conn, 1, 2, 0, 0)
        self.assertFalse(strict["passed"])
        self.assertEqual([(c["scope"], c["metric"]) for c in strict["checks"] if not c["passed"]],
                         [("ORDER", "no_longer_matched"), ("ORDER", "removed")])
        self.assertTrue(evaluate_gate(self.conn, 1, 2, 1, 1)["passed"])
        self.conn.execute(Result.__table__.delete())
        empty = evaluate_gate(self.conn, 1, 2, 0, 0)
        self.assertTrue(empty["empty"])
        self.assertFalse(empty["passed"])
        with self.assertRaises(ValueError):
            evaluate_gate(self.conn, 1, 2, -1, 0)

    def test_invalid_runs(self):
        for left, right, code in [(1, 1, 422), (1, 3, 422), (1, 4, 409), (1, 99, 404)]:
            with self.subTest(left=left, right=right), self.assertRaises(HTTPException) as err:
                compare_runs(self.conn, left, right)
            self.assertEqual(err.exception.status_code, code)
