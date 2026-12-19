"""A payment amount written as a string is plain decimal only."""

from __future__ import annotations

import unittest

import wallet.support  # noqa: F401 - puts hands/lib on sys.path
from teeny_hands import hand
from teeny_hands.wallet import pay


class PlainAmountTest(unittest.TestCase):
    def test_a_string_amount_is_plain_decimal_only(self):
        self.assertEqual(pay.amount_raw("25", "USDC"), 25_000_000)
        self.assertEqual(pay.amount_raw("0.000001", "USDC"), 1)
        self.assertEqual(pay.amount_raw(25, "USDC"), 25_000_000)
        for bad in ("1e2", "1_0", "+5", "nan", "inf", "0x10", "-5"):
            with self.assertRaises(hand.Refused, msg=bad) as caught:
                pay.amount_raw(bad, "USDC")
            self.assertEqual(caught.exception.detail["rule"], "amount")
