"""Regression tests for hands/lib/teeny_hands/moltbook/client.py."""

from __future__ import annotations

import unittest
from unittest import mock

from teeny_hands import hand
from teeny_hands.moltbook import client


class MoltbookClientSafetyTest(unittest.TestCase):
    def test_base_rejects_non_http_local_missing_host_userinfo_query_and_bad_urls(self):
        bad_urls = [
            "ftp://localhost/api",
            "file://127.0.0.1/etc/passwd",
            "https:///api/v1",
            "http://www.moltbook.com/api/v1",
            "https://moltbook.com/api/v1",
            "https://moltbook.com./api/v1",
            "https://MOLTBOOK.COM/api/v1",
            "https://user:pass@www.moltbook.com/api/v1",
            "https://@www.moltbook.com/api/v1",
            "https://www.moltbook.com/api/v1?x=1",
            "https://www.moltbook.com/api/v1#frag",
            "https://www.moltbook.com/api/v1?",
            "https://www.moltbook.com/api/v1#",
            "https://www.moltbook.com:99999/api/v1",
            "http://[not-an-ip]/api",
            "https://www.moltbook.com/api/v1\n",
            "https://www.moltbook.com/api/v1 ",
        ]
        for url in bad_urls:
            with self.subTest(url=url), mock.patch.object(hand, "setting", return_value=url):
                with self.assertRaises(hand.HandError):
                    client.base()

    def test_base_accepts_https_and_http_localhost(self):
        for url in (
            "https://www.moltbook.com/api/v1",
            "http://127.0.0.1:8080/api/v1",
            "http://localhost:8080",
            "http://[::1]:8080/api",
        ):
            with self.subTest(url=url), mock.patch.object(hand, "setting", return_value=url):
                self.assertEqual(client.base(), url)

    def test_identifiers_normalize_prefixes_and_reject_newlines(self):
        self.assertEqual(client.agent_name("U/alice_01"), "alice_01")
        self.assertEqual(client.agent_name("u/alice_01"), "alice_01")
        self.assertEqual(client.agent_name("_"), "_")
        self.assertEqual(client.submolt_name("M/General"), "general")
        self.assertEqual(client.submolt_name("m/general"), "general")
        self.assertEqual(client.object_id("abc_123", "id"), "abc_123")

        self.assertIsNone(client._AGENT.match("alice\n"))
        self.assertIsNone(client._SUBMOLT.match("general\n"))
        self.assertIsNone(client._ID.match("abc_123\n"))

        with self.assertRaises(hand.HandError):
            client.agent_name("u/alice\nbob")
        with self.assertRaises(hand.HandError):
            client.submolt_name("m/gen\neral")
        with self.assertRaises(hand.HandError):
            client.object_id("abc\ndef", "id")


if __name__ == "__main__":
    unittest.main()
