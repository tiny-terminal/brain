"""The LI.FI quote's numbers are plain decimal only."""

from __future__ import annotations

import unittest

import wallet.support  # noqa: F401 - puts hands/lib on sys.path
from teeny_hands import hand
from teeny_hands.wallet import lifi


class PlainNumbersTest(unittest.TestCase):
    def test_a_quote_number_is_plain_digits_only(self):
        self.assertEqual(lifi._int("1000000", "the input amount"), 1_000_000)
        self.assertEqual(lifi._int(5, "the input amount"), 5)
        for bad in ("1_0", "+5", " 5x", "5.0", "", "9" * 79, 5.0, True, None):
            with self.assertRaises(hand.Refused, msg=repr(bad)):
                lifi._int(bad, "the input amount")

    def test_a_usd_estimate_string_is_plain_decimal_only(self):
        self.assertEqual(lifi._usd("12.50", "the input"), 12_500_000)
        self.assertEqual(lifi._usd(12.5, "the input"), 12_500_000)
        for bad in ("1e2", "1_0", "+5", "nan", "inf"):
            with self.assertRaises(hand.Refused, msg=bad):
                lifi._usd(bad, "the input")
