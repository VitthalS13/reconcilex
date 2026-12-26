import unittest
from recon.ingest import read_csv, convert, flag_conflicting_ids, validate_mapping
from recon.mapping import suggest_fields
from recon.rules import build

class RulesTest(unittest.TestCase):
    def test_conflicting_ids_quarantine_all_occurrences(self):
        raw=b"internal_payment_id,merchant_order_id,gross_amount,currency\nI1,O1,10,USD\nI1,O2,20,USD\n"
        h,rows=read_csv(raw,"internal")
        mapping=suggest_fields(h,"internal")
        validate_mapping(h,mapping)
        converted=flag_conflicting_ids(list(convert(rows,mapping)))
        self.assertTrue(all(r["invalid_code"]=="SOURCE_ROW_ID_CONFLICT" for r in converted))
        normalized=[{"id":i,"kind":"internal","source_row":r["row_number"],"data":r["data"],
                     "invalid":r["invalid"],"invalid_code":r["invalid_code"]} for i,r in enumerate(converted,1)]
        results=build(normalized,"strict")
        keys=[e["work_key"] for _,e in results]
        self.assertEqual(len(keys),len(set(keys)))
        self.assertTrue(all(e["outcome"]=="INVALID_SOURCE_ROW" for _,e in results))
    def test_invalid_csv_rejected(self):
        with self.assertRaises(ValueError):read_csv(b"a,a\n1,2\n","bank")
    def test_unknown_mapping_rejected(self):
        with self.assertRaises(ValueError):validate_mapping(["id"],{"record_id":["id"]})

    def test_oversized_identifiers_are_quarantined(self):
        raw=("internal_payment_id,merchant_order_id,gross_amount,currency\n"
             + "X"*300 + "," + "O"*300 + ",10,USD\n").encode()
        h,rows=read_csv(raw,"internal")
        converted=list(convert(rows,suggest_fields(h,"internal")))[0]
        self.assertTrue(converted["invalid"])
        self.assertEqual(converted["data"]["record_id"],"ROW-2")
        self.assertNotIn("reference",converted["data"])
        self.assertEqual(len(converted["raw"]["internal_payment_id"]),300)
