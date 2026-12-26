"""Secret scan catches uppercase/mixed-case secret paths and contents-only paths."""

from __future__ import annotations

import unittest

from teeny_hands.gh import secretscan


class SecretScanTest(unittest.TestCase):
    def test_path_finding_is_case_insensitive_and_keeps_pub_exception(self):
        for secret_path in (
            "Secrets/token.txt",
            "STATE/session.json",
            "home/.SSH/config",
            ".ENV",
            ".Env.local",
            "certs/prod.PEM",
            "keys/ID_RSA",
            "keys/prod.KEY",
            "Teeny.env",
            "CORE.TOKEN",
            "OpenHuman.KEY",
        ):
            self.assertIsNotNone(secretscan.path_finding(secret_path), secret_path)
        self.assertIsNone(secretscan.path_finding("keys/ID_RSA.PUB"))
        self.assertIsNone(secretscan.path_finding("keys/id_ed25519.pub"))
        self.assertIsNone(secretscan.path_finding("src/app.py"))

    def test_scan_checks_path_rules_for_contents_only_entries(self):
        findings = secretscan.scan([], {".ENV": "PLAIN=1", "Secrets/a.txt": "hello"})
        self.assertEqual([f.path for f in findings], [".ENV", "Secrets/a.txt"])


if __name__ == "__main__":
    unittest.main()
