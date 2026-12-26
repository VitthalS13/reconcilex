import subprocess
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

class Scripts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.scripts = []
    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.scripts.append(dict(attrs))

class DashboardBundleTest(unittest.TestCase):
    def test_single_current_bundle(self):
        parser = Scripts()
        parser.feed((ROOT / "web/index.html").read_text())
        self.assertEqual(len(parser.scripts), 1)
        self.assertEqual(parser.scripts[0]["src"], "/studio.js?v=2.7.2-release-review")
        self.assertIn("defer", parser.scripts[0])
        subprocess.run([sys.executable, "tools/build_ui.py", "--check"], cwd=ROOT,
                       check=True, capture_output=True)
        bundle = (ROOT / "web/studio.js").read_text()
        self.assertLess(bundle.index("async function autoPanel("), bundle.index("async function runView("))

if __name__ == "__main__":
    unittest.main()
