"""Base URL, strict ASCII item_id, and user_name newline safety in hn.client."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from teeny_hands import hand
from teeny_hands.hn import client


class HnClientSafetyTest(unittest.TestCase):
    def test_base_rejects_unsafe_or_malformed_urls(self):
        bad_urls = [
            "http://hacker-news.firebaseio.com/v0",
            "file://localhost/etc/passwd",
            "ftp://127.0.0.1/v0",
            "https://",
            "https://user:pass@hacker-news.firebaseio.com/v0",
            "http://127.0.0.1@evil.example/v0",
            "https://hacker-news.firebaseio.com/v0?x=1",
            "https://hacker-news.firebaseio.com/v0?",
            "https://hacker-news.firebaseio.com/v0#frag",
            "https://hacker-news.firebaseio.com/v0#",
            "https://hacker-news.firebaseio.com/bad path",
            "https://[bad-host]/v0",
            "https://hacker-news.firebaseio.com:99999/v0",
        ]
        for url in bad_urls:
            with self.subTest(url=url), mock.patch.object(hand, "setting", return_value=url):
                with self.assertRaises(hand.HandError):
                    client._base("HN_API_BASE", client.API_BASE)

    def test_item_id_requires_strict_ascii_digits_or_non_bool_int(self):
        self.assertEqual(client.item_id(12345), 12345)
        self.assertEqual(client.item_id(" 98765 "), 98765)
        for bad in (True, False, 0, -1, 10**10, "+42", "1_000", "١٢٣", "1" * 5000, 12.0, None):
            with self.subTest(bad=bad):
                with self.assertRaises(hand.HandError):
                    client.item_id(bad)

    def test_user_name_rejects_embedded_or_trailing_newlines(self):
        self.assertEqual(client.user_name("pg"), "pg")
        self.assertIsNone(client._USER.match("pg\n"))
        with self.assertRaises(hand.HandError):
            client.user_name("alice\nbob")


if __name__ == "__main__":
    unittest.main()
