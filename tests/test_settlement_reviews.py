import subprocess
import sys
import unittest


class SettlementReviewsTest(unittest.TestCase):
    def test_review_lifecycle(self):
        subprocess.run([sys.executable, "-m", "tests.exercise_settlement_reviews"], check=True, timeout=90)
