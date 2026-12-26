import subprocess
import sys
import unittest


class SettlementLinksTest(unittest.TestCase):
    def test_validation(self):
        subprocess.run([sys.executable, "-m", "tests.exercise_settlement_links"], check=True, timeout=60)
