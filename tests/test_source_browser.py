import subprocess, sys, unittest
from pathlib import Path

class SourceBrowserTest(unittest.TestCase):
    def test_source_browser(self):
        subprocess.run([sys.executable,"-m","tests.exercise_source_browser"],check=True,
                       cwd=Path(__file__).resolve().parent.parent,timeout=180)
