import subprocess, sys, unittest
from pathlib import Path

class CasesTest(unittest.TestCase):
    def test_case_lifecycle(self):
        subprocess.run([sys.executable,"-m","tests.exercise_cases"],check=True,
                       cwd=Path(__file__).resolve().parent.parent,timeout=180)
