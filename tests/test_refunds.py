"""Explicit refund links, monetary checks and approval boundaries."""
import copy
import subprocess
import sys
import unittest
from pathlib import Path

from recon.ingest import read_csv, convert, flag_conflicting_ids
from recon.mapping import suggest_fields
from recon.rules import build

ROOT = Path(__file__).resolve().parent.parent
CONFIG = {"currency":"USD","rate":"0.02","fixed":"0.30","window_days":3,
          "minor_units":2,"refund_fee":"0.00"}

def sample():
    rows = []
    for kind in ("internal", "processor", "bank"):
        headers, raw = read_csv((ROOT / "fixtures/grouped-refunds" / (kind + ".csv")).read_bytes(), kind)
        mapping = suggest_fields(headers, kind)
        for row in flag_conflicting_ids(list(convert(raw, mapping))):
            assert not row["invalid"], row
            rows.append({"id":len(rows)+1, "kind":kind, "source_row":row["row_number"],
                         "data":row["data"]})
    return rows

def result(rows, scope="ORDER", key="O1", config=None, policy="refunds_v1"):
    return next(e for _, e in build(rows, policy, config or CONFIG)
                if e["result_scope"] == scope and e["work_key"] == key)

class RefundRulesTest(unittest.TestCase):
    def test_partial_links_and_settlement(self):
        rows = sample()
        e = result(rows)
        self.assertEqual((e["outcome"],e["refund_state"]), ("REFUND_MATCHED","PARTIAL"))
        self.assertTrue(e["group_review_required"])
        self.assertEqual([(x["refund_id"],x["capture_id"]) for x in e["links"]],
                         [("R1","P1"),("R2","P2"),("R3","P1")])
        self.assertEqual(e["expected"], "30.00")
        self.assertEqual(result(rows,"SETTLEMENT","B1")["outcome"], "MATCHED")
        self.assertEqual(result(rows, policy="grouped_v1")["outcome"], "AMBIGUOUS_MATCH")

    def test_invalid_evidence(self):
        changes = [
            (3,"capture_reference","", "Each refund"),
            (3,"capture_reference","UNKNOWN", "Each refund"),
            (3,"timestamp","2025-12-31T10:00:00Z","precedes"),
            (3,"timestamp","2026-01-02T10:00:00","Timezone"),
            (3,"amount","-61.00","fee or net"),
            (3,"fee","1.00","fee or net"),
            (3,"net_amount","-9.00","fee or net"),
            (3,"amount","10.00","negative"),
            (3,"status","FAILED","status"),
            (3,"currency","EUR","currency"),
            (0,"amount","101.00","totals differ"),
            (0,"status","REFUNDED","status conflicts"),
            (1,"fee","0.00","Capture fee"),
            (1,"tax","1.00","tax"),
            (1,"timestamp","2026-01-06T10:00:00Z","time window"),
            (3,"amount","-10.001","precision"),
        ]
        for i, field, value, message in changes:
            with self.subTest(field=field,value=value):
                rows = sample()
                rows[i]["data"][field] = value
                e = result(rows)
                self.assertIn(e["outcome"], ("UNVERIFIED","CURRENCY_MISMATCH"))
                self.assertIn(message, " ".join(e["issues"]))

    def test_over_refund_and_cross_order(self):
        rows = sample()
        rows[3]["data"].update(amount="-56.00",net_amount="-56.00")
        self.assertIn("exceed", " ".join(result(rows)["issues"]))
        rows = sample()
        rows[3]["data"]["reference"] = "O2"
        self.assertEqual(result(rows)["outcome"], "UNVERIFIED")
        self.assertEqual(result(rows,key="O2")["outcome"], "UNVERIFIED")
        rows = sample()
        rows[3]["data"].pop("reference")
        self.assertEqual(result(rows)["outcome"], "UNVERIFIED")

    def test_full_and_configured_refund_fee(self):
        rows = sample()
        rows[0]["data"]["status"] = "REFUNDED"
        rows[3]["data"].update(amount="-55.00",net_amount="-55.00")
        rows[5]["data"].update(amount="-5.00",net_amount="-5.00")
        rows[4]["data"].update(amount="-40.00",net_amount="-40.00")
        self.assertEqual(result(rows)["refund_state"], "FULL")
        rows = sample()
        rows[3]["data"].update(fee="0.50",net_amount="-10.50")
        config = {**CONFIG,"refund_fee":"0.50"}
        self.assertEqual(result(rows,config=config)["outcome"], "UNVERIFIED")
        for i in (4,5):
            rows[i]["data"]["fee"] = "0.50"
            from decimal import Decimal
            rows[i]["data"]["net_amount"] = str(Decimal(rows[i]["data"]["amount"]) - Decimal("0.50"))
        rows[6]["data"]["amount"] = "65.90"
        self.assertEqual(result(rows,config=config)["outcome"], "REFUND_MATCHED")
        self.assertEqual(result(rows,"SETTLEMENT","B1",config)["outcome"], "MATCHED")

    def test_duplicates_and_multiple_internal(self):
        rows = sample()
        duplicate = copy.deepcopy(rows[3]); duplicate["id"] = 99; rows.append(duplicate)
        self.assertEqual(result(rows)["outcome"], "DUPLICATE_PROCESSOR")
        rows = sample()
        rows[0]["data"].update(amount="60.00",status="CAPTURED")
        extra = copy.deepcopy(rows[0]); extra["id"] = 99
        extra["data"].update(record_id="I2",amount="40.00"); rows.append(extra)
        self.assertEqual(result(rows)["outcome"], "REFUND_MATCHED")
        extra["data"]["status"] = "REFUNDED"
        self.assertEqual(result(rows)["outcome"], "UNVERIFIED")

    def test_api_workflow(self):
        subprocess.run([sys.executable,"-m","tests.exercise_refunds"],cwd=ROOT,check=True,timeout=180)

if __name__ == "__main__":
    unittest.main()
