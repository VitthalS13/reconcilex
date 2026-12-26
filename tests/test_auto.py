import subprocess, sys, unittest
from pathlib import Path
class AutoTest(unittest.TestCase):
    def test_automatic_approval(self):
        subprocess.run([sys.executable,"-m","tests.exercise_auto"],check=True,
            cwd=Path(__file__).resolve().parent.parent,timeout=180)
    def test_approval_recovery(self):
        subprocess.run([sys.executable,"-m","tests.exercise_auto_recovery"],check=True,
            cwd=Path(__file__).resolve().parent.parent,timeout=180)
