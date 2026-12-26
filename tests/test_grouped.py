"""Opt-in grouped orders retain source membership and require human approval."""
import copy
import json
import os
import tempfile
import unittest
import uuid

from recon.rules import build

CONFIG = {"currency":"USD","rate":"0.02","fixed":"0.30","window_days":3,"minor_units":2}

def sample():
    rows = []
    def add(kind, rid, amount, **extra):
        rows.append({"id":len(rows)+1,"kind":kind,"source_row":len(rows)+2,
                     "data":{"record_id":rid,"amount":amount,"currency":"USD",
                             "reference":"O1","timestamp":"2026-01-01T10:00:00Z",**extra}})
    add("internal","I1","60.00",status="CAPTURED")
    add("internal","I2","40.00",status="CAPTURED")
    add("processor","P1","70.00",status="SETTLED",event_type="CAPTURE",fee="1.70",
        net_amount="68.30",settlement_reference="B1",timestamp="2026-01-01T11:00:00Z")
    add("processor","P2","30.00",status="SETTLED",event_type="CAPTURE",fee="0.90",
        net_amount="29.10",settlement_reference="B1",timestamp="2026-01-01T12:00:00Z")
    add("bank","B1E","97.40",status="CREDITED",settlement_reference="B1",
        timestamp="2026-01-02T10:00:00Z")
    return rows

def order(rows, policy="grouped_v1"):
    return next(e for _, e in build(rows, policy, CONFIG)
                if e["result_scope"]=="ORDER" and e["work_key"]=="O1")

class GroupedRulesTest(unittest.TestCase):
    def test_group_totals_and_legacy_behavior(self):
        e=order(sample())
        self.assertEqual((e["outcome"],e["reason_code"]),("MATCHED","L1_GROUP_TOTAL_MATCH"))
        self.assertTrue(e["group_review_required"])
        self.assertEqual(e["links"][0]["pairing"],"not_inferred")
        self.assertEqual(e["allocation_ids"],[1,2,3,4])
        self.assertEqual(order(sample(),"custom_v1")["outcome"],"AMBIGUOUS_MATCH")

    def test_reject_unsafe_groups(self):
        mutations = [
            (2,"amount","71.00","UNVERIFIED"),
            (1,"amount","41.00","AMOUNT_MISMATCH"),
            (0,"currency","EUR","CURRENCY_MISMATCH"),
            (0,"status","FAILED","UNVERIFIED"),
            (2,"fee","1.00","UNVERIFIED"),
            (2,"net_amount","0.00","UNVERIFIED"),
            (2,"tax","1.00","UNVERIFIED"),
            (2,"timestamp","2026-01-05T10:00:00Z","UNVERIFIED"),
            (2,"timestamp","2026-01-01T09:00:00Z","UNVERIFIED"),
            (2,"timestamp","2026-01-01T11:00:00","UNVERIFIED"),
            (2,"event_type","REFUND","AMBIGUOUS_MATCH"),
            (3,"record_id","P1","DUPLICATE_PROCESSOR"),
            (1,"record_id","I1","DUPLICATE_INTERNAL"),
        ]
        for index,field,value,outcome in mutations:
            with self.subTest(field=field,value=value):
                rows=sample()
                rows[index]["data"][field]=value
                self.assertEqual(order(rows)["outcome"],outcome)

    def test_single_to_many_and_many_to_single(self):
        rows=sample()
        rows[0]["data"]["amount"]="100.00"
        del rows[1]
        self.assertTrue(order(rows)["group_review_required"])
        rows=sample()
        rows[2]["data"].update(amount="100.00",fee="2.30",net_amount="97.70")
        del rows[3]
        self.assertTrue(order(rows)["group_review_required"])

class GroupedApiTest(unittest.TestCase):
    def test_manual_approval_and_no_auto(self):
        # Run in a subprocess so database configuration cannot leak between tests.
        import subprocess, sys
        subprocess.run([sys.executable,"-m","tests.exercise_grouped"],check=True,timeout=120)
