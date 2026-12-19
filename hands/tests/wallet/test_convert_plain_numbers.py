"""The deBridge quote's numbers and the approval wait are plain decimal only."""

from __future__ import annotations

import unittest
from unittest import mock

import wallet.support  # noqa: F401 - puts hands/lib on sys.path
from teeny_hands import hand
from teeny_hands.wallet import convert


class PlainNumbersTest(unittest.TestCase):
    def test_a_quote_number_is_plain_digits_only(self):
        self.assertEqual(convert._int("1000000", "the input amount"), 1_000_000)
        self.assertEqual(convert._int(5, "the input amount"), 5)
        for bad in ("1_0", "+5", " 5x", "5.0", "", "9" * 79, 5.0, True, None):
            with self.assertRaises(hand.Refused, msg=repr(bad)):
                convert._int(bad, "the input amount")

    def test_a_usd_estimate_string_is_plain_decimal_only(self):
        self.assertEqual(convert._usd("12.50", "the input"), 12_500_000)
        self.assertEqual(convert._usd(12.5, "the input"), 12_500_000)
        for bad in ("1e2", "1_0", "+5", "nan", "inf"):
            with self.assertRaises(hand.Refused, msg=bad):
                convert._usd(bad, "the input")

    def test_the_approval_wait_cannot_be_nan_or_endless(self):
        for raw, want in (("nan", 120.0), ("inf", 120.0), ("-5", 120.0), ("lots", 120.0),
                          ("30", 30.0), ("99999", 3600.0), (None, 120.0)):
            with mock.patch("teeny_hands.hand.setting", return_value=raw):
                self.assertEqual(
                    convert._seconds("WALLET_APPROVAL_WAIT_SECONDS", 120.0, 1.0, 3600.0), want, raw)
        with mock.patch("teeny_hands.hand.setting", return_value="0"):
            self.assertEqual(convert._seconds("WALLET_APPROVAL_POLL_SECONDS", 3.0, 0.1, 60.0), 0.1)
