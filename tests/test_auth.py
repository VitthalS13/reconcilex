import subprocess
import sys
import os
import tempfile
import unittest
from pathlib import Path

class AuthTest(unittest.TestCase):
    def test_required_authentication(self):
        subprocess.run([sys.executable, "-m", "tests.exercise_auth"], check=True,
            cwd=Path(__file__).resolve().parent.parent, timeout=120)

    def test_local_account_management(self):
        root = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory(prefix="rx-cli-") as temp:
            env = dict(os.environ, DATABASE_URL="sqlite:///" + str(Path(temp) / "accounts.db"),
                       RECON_AUTH_MODE="required")
            def command(*args):
                return subprocess.run([sys.executable, "-c", """
import sys
from unittest.mock import patch
from recon.auth_cli import main
sys.argv = ['auth_cli', *sys.argv[1:]]
with patch('getpass.getpass', return_value='test-only-long-password'):
    main()
""", *args], cwd=root, env=env, check=True, capture_output=True, text=True).stdout
            command("create-user", "alice", "--role", "analyst")
            command("set-role", "alice", "--role", "reviewer")
            command("disable-user", "alice")
            self.assertIn("alice reviewer False", command("list-users"))
            command("enable-user", "alice")
            command("reset-password", "alice")
            command("revoke-sessions", "alice")
            self.assertIn("alice reviewer True", command("list-users"))
