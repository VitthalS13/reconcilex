import subprocess, sys, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent

class RecoveryTest(unittest.TestCase):
    def test_failure_recovery(self):
        subprocess.run([sys.executable,"-m","tests.exercise_recovery"],cwd=ROOT,check=True,timeout=300)
