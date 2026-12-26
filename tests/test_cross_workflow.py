import subprocess
import sys
import unittest


class CrossWorkflowTest(unittest.TestCase):
    def test_settlement_ownership(self):
        subprocess.run([sys.executable, "-m", "tests.exercise_cross_workflow"], check=True, timeout=90)
