import unittest
from recon.suggestions import compare, amount, instant

class SuggestionSignalsTest(unittest.TestCase):
    def test_exact_amount_currency_and_time_are_only_signals(self):
        a={"kind":"internal","data":{"record_id":"I1","reference":"O1","amount":"100.00",
            "currency":"USD","timestamp":"2026-01-01T10:00:00Z"}}
        b={"kind":"processor","data":{"record_id":"P1","reference":"O2","amount":"100",
            "currency":"USD","timestamp":"2026-01-01T11:00:00Z"}}
        score, shared, differences, strong=compare(b,a)
        self.assertTrue(strong)
        self.assertIn("amount",shared)
        self.assertIn("reference",differences)
        self.assertGreater(score,0)
        b["data"].pop("timestamp")
        self.assertFalse(compare(b,a)[3])
    def test_invalid_values_do_not_supply_signals(self):
        self.assertIsNone(amount("NaN"))
        self.assertIsNone(instant("2026-99-99T99:99:99Z"))
        self.assertIsNone(instant("2026-01-01T12:00:00"))
    def test_reference_is_not_proof(self):
        a={"kind":"internal","data":{"record_id":"I1","reference":"O1","currency":"USD"}}
        b={"kind":"processor","data":{"record_id":"P1","reference":"O1","currency":"EUR"}}
        _, shared, differences, strong=compare(b,a)
        self.assertTrue(strong)
        self.assertIn("currency",differences)
        self.assertIn("reference",shared)

if __name__=="__main__":unittest.main()
