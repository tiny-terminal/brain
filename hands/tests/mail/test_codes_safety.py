"""Safety regressions for mail/codes.py: Unicode word boundaries and non-ASCII
digits, IPv6/MAC colon chains in security emails, and non-string payloads."""

from __future__ import annotations

import unittest

from .support import Scratch
from teeny_hands.mail import codes


class CodesSafetyTest(Scratch):
    def test_unicode_words_and_non_ascii_digits_do_not_produce_false_codes(self):
        self.assertEqual(codes.find_codes("Verify login for user josé1234 or café5678"), [])
        self.assertEqual(codes.find_codes("Security check finished in 1234µs"), [])
        self.assertEqual(codes.find_codes("Your one-time code: １２３-４５６"), [])

    def test_ipv6_and_mac_addresses_are_not_extracted_as_codes(self):
        self.assertEqual(
            codes.find_codes("New sign-in from IP 2001:0DB8:85A3:0000:0000:8A2E:0370:7334"),
            [],
        )
        self.assertEqual(
            codes.find_codes("Security alert for device 00:1A:2B:3C:4D:5E"),
            [],
        )
        self.assertEqual(codes.find_codes("Verification code:482913"), ["482913"])
        self.assertEqual(codes.find_codes("Verification code: 482913"), ["482913"])

    def test_non_string_inputs_return_empty_results(self):
        for bad in (None, 12345, ["code 482913"], {"text": "code 482913"}):
            self.assertEqual(codes.find_codes(bad), [])  # type: ignore[arg-type]
            self.assertEqual(codes.find_links(bad), ([], 0))  # type: ignore[arg-type]
            self.assertEqual(codes.extract(bad), {"codes": [], "links": [], "withheld_links": 0})  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()

    def test_compressed_ipv6_addresses_are_not_extracted_as_codes(self):
        for msg in (
            "New sign-in from IP fe80::1234",
            "Security alert: login from 2001:db8::1234:5678",
            "Verification attempt from ::1234",
        ):
            self.assertEqual(codes.find_codes(msg), [], msg)
        self.assertEqual(codes.find_codes("Your verification code:482913"), ["482913"])
