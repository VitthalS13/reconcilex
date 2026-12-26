import subprocess
import sys
import unittest


class SettlementSuggestionsTest(unittest.TestCase):
    def test_suggestions(self):
        subprocess.run([sys.executable, "-m", "tests.exercise_settlement_suggestions"], check=True, timeout=90)
