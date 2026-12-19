"""WALLET_CONVERT_LOSS_BPS refuses an over-long number as a cap, not a crash."""

from __future__ import annotations

import unittest

import wallet.support  # noqa: F401 - puts hands/lib on sys.path
from teeny_hands.wallet import caps


class LossBpsTest(unittest.TestCase):
    def test_a_plain_value_is_read(self):
        self.assertEqual(caps._loss_bps({caps.CONVERT_LOSS_BPS: "300"}), 300)
        self.assertEqual(caps._loss_bps({}), caps.DEFAULT_LOSS_BPS)

    def test_an_over_long_number_is_a_caps_error(self):
        for raw in ("9" * 5000, "0" * 5000 + "1", "10000"):
            with self.subTest(length=len(raw)):
                with self.assertRaises(caps.CapsError):
                    caps._loss_bps({caps.CONVERT_LOSS_BPS: raw})


if __name__ == "__main__":
    unittest.main()
