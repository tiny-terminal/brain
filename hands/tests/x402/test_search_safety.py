"""Safety regression tests for teeny_hands.x402.search."""

from __future__ import annotations

import unittest
from unittest import mock

from teeny_hands import hand
from teeny_hands.x402 import search


class X402SearchSafetyTest(unittest.TestCase):
    def test_url_refuses_bad_port_malformed_brackets_empty_userinfo_and_controls(self):
        for bad in (
            "https://example.com:abc/p",
            "https://[bad/p",
            "https://@example.com/p",
            "https://:@example.com/p",
            "https://example.com/a b",
            "https://example.com/a\nb",
        ):
            with self.subTest(url=bad):
                with self.assertRaises(hand.Refused) as caught:
                    search._url(bad)
                self.assertEqual(caught.exception.detail["rule"], "urls")
        self.assertEqual(search._url(" https://example.com:8443/path?x=1 "), "https://example.com:8443/path?x=1")

    def test_urls_refuses_bytes_and_bytearray(self):
        for bad in (b"https://example.com", bytearray(b"https://example.com")):
            with self.assertRaises(hand.Refused):
                search._urls(bad)

    def test_ask_rejects_boolean_status_and_recursion_error_json(self):
        with mock.patch("teeny_hands.wallet.x402.fetch", return_value={"status": True, "body": "{}"}):
            with self.assertRaises(hand.HandError):
                search._ask("exa", "https://api.exa.ai/search", {"q": "x"}, 10_000, core=lambda *a, **k: {})

        with (
            mock.patch("teeny_hands.wallet.x402.fetch", return_value={"status": 200, "body": "{}"}),
            mock.patch("teeny_hands.x402.search.json.loads", side_effect=RecursionError("deep")),
        ):
            with self.assertRaises(hand.HandError):
                search._ask("exa", "https://api.exa.ai/search", {"q": "x"}, 10_000, core=lambda *a, **k: {})

        self.assertEqual(search._paid_micro(True), 0)


if __name__ == "__main__":
    unittest.main()
