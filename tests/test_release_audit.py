import unittest
from tools.release_audit import findings, sensitive_path


class ReleaseAuditTest(unittest.TestCase):
    def test_sensitive_paths(self):
        for name in (".env", "config/.env.local", "backup.dump", "keys/server.pem"):
            self.assertTrue(sensitive_path(name), name)
        self.assertFalse(sensitive_path(".env.example"))

    def test_patterns_do_not_return_secret_values(self):
        key = b"AKIA" + b"A" * 16
        self.assertEqual(findings("example.txt", key), ["AWS access key"])
        self.assertEqual(findings("example.txt", b"ordinary text"), [])
        self.assertEqual(findings("image.png", b"\0" + key), [])
        self.assertEqual(findings("secret.key", b""), ["sensitive filename"])


if __name__ == "__main__":
    unittest.main()
