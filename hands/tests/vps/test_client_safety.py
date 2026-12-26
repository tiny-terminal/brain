"""Base URL validation, finite cost checks, non-bool OS IDs, and EQVPS port formatting."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from teeny_hands import hand
from teeny_hands.vps import client


class VpsClientSafetyTest(unittest.TestCase):
    def test_base_rejects_unsafe_urls(self):
        bad_urls = [
            "http://api.vultr.com/v2",
            "file://localhost/etc/passwd",
            "ftp://127.0.0.1/v2",
            "https://",
            "https://user:pass@api.vultr.com/v2",
            "http://127.0.0.1@evil.example/v2",
            "https://api.vultr.com/v2?x=1",
            "https://api.vultr.com/v2?",
            "https://api.vultr.com/v2#frag",
            "https://api.vultr.com/v2#",
            "https://api.vultr.com/bad path",
            "https://[not-ip]/v2",
            "https://api.vultr.com:99999/v2",
        ]
        for url in bad_urls:
            with self.subTest(url=url), mock.patch.object(hand, "setting", return_value=url):
                with self.assertRaises(hand.HandError):
                    client._base("VULTR_API_BASE", "https://api.vultr.com/v2")

    def test_cost_rejects_inf_nan_bool_and_non_positive(self):
        self.assertEqual(client._cost(5), 5.0)
        for bad in (float("inf"), float("-inf"), float("nan"), True, False, 0, -3.5, "5"):
            with self.subTest(bad=bad):
                self.assertIsNone(client._cost(bad))

    def test_plans_skips_bool_os_ids(self):
        class FakeApi:
            def call(self, method, path, **kw):
                if path == "/plans":
                    return {"plans": [{"id": "vc2-1", "monthly_cost": 5, "locations": ["ewr"]}]}
                return {"os": [{"name": "BadBool", "id": True}, {"name": "Ubuntu 24.04", "id": 2284}]}
        rows = client.plans("vultr", FakeApi())
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].systems, {"Ubuntu 24.04": 2284})

    def test_address_omits_missing_or_invalid_eqvps_port(self):
        self.assertEqual(client.address("eqvps", {"access": {"host": "1.2.3.4", "port": 2222}}), "1.2.3.4:2222")
        self.assertEqual(client.address("eqvps", {"access": {"host": "1.2.3.4", "port": None}}), "1.2.3.4")
        self.assertEqual(client.address("eqvps", {"access": {"host": "1.2.3.4", "port": True}}), "1.2.3.4")
        self.assertEqual(client.address("eqvps", {"access": {"host": "1.2.3.4"}}), "1.2.3.4")


if __name__ == "__main__":
    unittest.main()
