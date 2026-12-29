"""Regression tests for teeny_hands.websites URL credential, port, and trailing-dot checks."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands import websites  # noqa: E402


class WebsitesUrlValidationTests(unittest.TestCase):
    def test_empty_userinfo_at_sign_is_rejected_by_open_web_and_allowed(self) -> None:
        for url in ("https://@example.com/", "https://:@example.com/", "https://user:@example.com/"):
            self.assertEqual(websites.open_web(url), "no credentials in the URL", url)
            self.assertFalse(websites.allowed(url, ["example.com"]), url)

    def test_multiple_trailing_dots_and_invalid_ports_are_rejected(self) -> None:
        self.assertIsNone(websites.open_web("https://example.com./path"))
        self.assertTrue(websites.allowed("https://example.com./path", ["example.com"]))

        for bad_dots in ("https://example.com../", "https://example.com..../"):
            self.assertEqual(websites.open_web(bad_dots), "not a public host", bad_dots)
            self.assertFalse(websites.allowed(bad_dots, ["example.com"]), bad_dots)

        for bad_port in ("https://example.com:99999/", "https://example.com:badport/"):
            self.assertIsNotNone(websites.open_web(bad_port), bad_port)
            self.assertFalse(websites.allowed(bad_port, ["example.com"]), bad_port)


if __name__ == "__main__":
    unittest.main()
