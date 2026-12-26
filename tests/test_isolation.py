import subprocess, sys, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent

class IsolationTest(unittest.TestCase):
    def test_isolation(self):
        subprocess.run([sys.executable,"-m","tests.exercise_isolation"],cwd=ROOT,check=True,timeout=90)
