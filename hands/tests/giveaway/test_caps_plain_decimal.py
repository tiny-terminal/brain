"""Giveaway caps and amounts are plain decimal only, never Decimal's or int()'s wider reading."""

from __future__ import annotations

import unittest

from giveaway.support import CAPS  # noqa: F401 - puts hands/lib on sys.path
from teeny_hands.giveaway import caps


class PlainCapsTest(unittest.TestCase):
    def test_a_tiny_amount_string_is_plain_decimal_only(self):
        self.assertEqual(caps.to_atomic("1234.5", "x"), 1_234_500_000)
        self.assertEqual(caps.to_atomic(5, "x"), 5_000_000)
        for bad in ("1e2", "1_0", "+5", "nan", "inf", "0x10"):
            with self.assertRaises(ValueError, msg=bad):
                caps.to_atomic(bad, "x")

    def test_a_whole_cap_is_plain_digits_only(self):
        good = {k: v for k, v in CAPS.items() if k in caps.CAP_KEYS}
        for key in ("GIVEAWAY_ROUNDS_PER_WEEK", "GIVEAWAY_CLAWBACK_DAYS", "GIVEAWAY_X_LOOKUPS_PER_ROUND"):
            for bad in ("1_0", "+5", "5.0", "9" * 19):
                with self.assertRaises(caps.CapsError, msg=f"{key}={bad}"):
                    caps.load({**good, key: bad})
        for key in ("GIVEAWAY_POOL_MAX_TINY", "GIVEAWAY_SEASON_MAX_TINY", "GIVEAWAY_MAX_PER_WINNER_TINY"):
            with self.assertRaises(caps.CapsError, msg=key):
                caps.load({**good, key: "1e2"})
