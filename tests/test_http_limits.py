import subprocess
import sys
import unittest
from pathlib import Path


class RequestLimitTest(unittest.TestCase):
    def test_request_limits(self):
        subprocess.run([sys.executable, "-m", "tests.exercise_http_limits"],
                       cwd=Path(__file__).resolve().parent.parent, check=True, timeout=60)
