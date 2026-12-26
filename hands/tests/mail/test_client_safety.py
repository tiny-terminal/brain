"""Regression tests for hands/lib/teeny_hands/mail/client.py."""

from __future__ import annotations

import unittest
from unittest import mock

from teeny_hands import hand
from teeny_hands.mail import client


class MailClientSafetyTest(unittest.TestCase):
    def test_base_rejects_non_http_local_missing_host_userinfo_query_and_bad_urls(self):
        for bad in (
            "ftp://localhost/v0",
            "file://127.0.0.1/etc/passwd",
            "https:///v0",
            "http://api.agentmail.to/v0",
            "https://user:pass@api.agentmail.to/v0",
            "https://@api.agentmail.to/v0",
            "https://api.agentmail.to/v0?x=1",
            "https://api.agentmail.to/v0#frag",
            "https://api.agentmail.to/v0?",
            "https://api.agentmail.to:99999/v0",
            "http://[not-an-ip]/v0",
            "https://api.agentmail.to/v0\n",
        ):
            with self.subTest(url=bad), mock.patch.object(hand, "setting", return_value=bad):
                with self.assertRaises(hand.HandError):
                    client.base()

        for ok in ("https://api.agentmail.to/v0", "http://127.0.0.1:8080/v0", "http://localhost:8080", "http://[::1]:8080"):
            with self.subTest(url=ok), mock.patch.object(hand, "setting", return_value=ok):
                self.assertEqual(client.base(), ok)

    def test_label_address_and_message_id_reject_newlines_and_del(self):
        self.assertEqual(client.label("unread"), "unread")
        self.assertIsNone(client._LABEL.match("unread\n"))
        self.assertIsNone(client._BARE.match("a@b.co\n"))
        with self.assertRaises(hand.HandError):
            client.label("unread\n")
        with self.assertRaises(hand.HandError):
            client.message_id("msg\x7fid")
        self.assertEqual(client.address("Alice <Alice@Example.COM>"), "alice@example.com")


if __name__ == "__main__":
    unittest.main()
