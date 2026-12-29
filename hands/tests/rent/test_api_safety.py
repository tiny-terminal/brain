"""Base URL validation, empty-key redaction, and retry_after checks in rent.api."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from teeny_hands import hand
from teeny_hands.rent import api


class RentApiSafetyTest(unittest.TestCase):
    def test_base_rejects_unsafe_or_malformed_urls(self):
        bad_urls = [
            "http://rentahuman.ai",
            "file://localhost/etc/passwd",
            "ftp://127.0.0.1/api",
            "https://",
            "https://user:pass@rentahuman.ai",
            "http://127.0.0.1@evil.example",
            "https://rentahuman.ai?foo=1",
            "https://rentahuman.ai?",
            "https://rentahuman.ai#frag",
            "https://rentahuman.ai#",
            "https://rentahuman.ai/bad path",
            "https://rentahuman.ai/bad\npath",
            "https://[not-an-ip]",
            "https://rentahuman.ai:99999",
        ]
        for url in bad_urls:
            with self.subTest(url=url), mock.patch.object(hand, "setting", return_value=url):
                with self.assertRaises(hand.HandError):
                    api.base()

    def test_base_accepts_https_and_loopback_http(self):
        for url, expected in [
            ("https://rentahuman.ai/", "https://rentahuman.ai"),
            ("http://127.0.0.1:8080/", "http://127.0.0.1:8080"),
            ("http://localhost:9000", "http://localhost:9000"),
            ("http://[::1]:9000/", "http://[::1]:9000"),
        ]:
            with self.subTest(url=url), mock.patch.object(hand, "setting", return_value=url):
                self.assertEqual(api.base(), expected)

    def test_clip_does_not_corrupt_text_when_key_is_empty(self):
        self.assertEqual(api._clip("boom", ""), "boom")
        self.assertEqual(api._clip("bad rah_secret_123 here", "rah_secret_123"), "bad [the key] here")
        self.assertEqual(api._clip("err\ud800msg", "k"), "err?msg")

    def test_retry_after_rejects_bool_non_finite_negative_and_strings(self):
        self.assertEqual(api._retry_after(0), 0.0)
        self.assertEqual(api._retry_after(12.5), 12.5)
        for bad in (True, False, -1, 10**400, -(10**400), float("nan"), float("inf"), float("-inf"), "30", None, {}):
            with self.subTest(bad=bad):
                self.assertIsNone(api._retry_after(bad))


if __name__ == "__main__":
    unittest.main()
