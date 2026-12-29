"""Safety tests for hands/lib/teeny_hands/websites.py URL guards."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands import websites  # noqa: E402


class WebsitesSafetyTest(unittest.TestCase):
    def test_empty_userinfo_is_rejected_by_open_web_and_allowed(self) -> None:
        for url in ("https://@example.com/ok", "https://:@example.com/ok", "https://user:@example.com/ok"):
            with self.subTest(url=url):
                self.assertEqual(websites.open_web(url), "no credentials in the URL")
                self.assertFalse(websites.allowed(url, ["example.com"]))

    def test_malformed_or_out_of_range_ports_are_rejected_while_valid_ports_pass(self) -> None:
        for bad in ("https://example.com:bad/ok", "https://example.com:99999/ok", "https://example.com:-1/ok"):
            with self.subTest(url=bad):
                self.assertIsNotNone(websites.open_web(bad))
                self.assertFalse(websites.allowed(bad, ["example.com"]))
        self.assertIsNone(websites.open_web("https://example.com:443/ok"))
        self.assertTrue(websites.allowed("https://example.com:443/ok", ["example.com"]))

    def test_non_string_and_control_char_urls_fail_cleanly_without_crashing(self) -> None:
        for bad in (None, 123, b"https://example.com/ok", ["https://example.com"], " https://example.com/ok", "https://example.com/ok\r\n", "https://example.com/a\x00b", "https://example.com/a\x7fb"):
            with self.subTest(url=repr(bad)):
                self.assertIsNotNone(websites.open_web(bad))  # type: ignore[arg-type]
                self.assertFalse(websites.allowed(bad, ["example.com"]))  # type: ignore[arg-type]
                self.assertEqual(websites.host_of(bad), "")  # type: ignore[arg-type]
                self.assertFalse(websites.denied(bad, ["example.com"]))  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
