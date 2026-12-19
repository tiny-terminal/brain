"""A receipt ID is bounded plain digits; a longer one is refused, not a crash."""

from __future__ import annotations

import unittest

import wallet.support  # noqa: F401 - puts hands/lib on sys.path
from teeny_hands import hand
from teeny_hands.wallet import reads


class ReceiptIdTest(unittest.TestCase):
    def test_an_overlong_receipt_id_is_refused_not_a_crash(self):
        for bad in ("9" * 5000, "buy-" + "9" * 5000, "9" * 19, "buy-" + "9" * 19, "1_0", "+5"):
            with self.assertRaises(hand.Refused, msg=bad[:20]) as caught:
                reads.receipt_for(bad)
            self.assertEqual(caught.exception.detail["rule"], "unknown")
