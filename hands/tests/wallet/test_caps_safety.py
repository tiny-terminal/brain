"""Safety regression tests for teeny_hands.wallet.caps."""

from __future__ import annotations

import unittest

from teeny_hands.wallet import caps


class CapsSafetyTest(unittest.TestCase):
    def test_dollars_to_micro_rejects_underflow_overflow_and_underscores(self):
        for bad in ("1e-999999999", "1e-7", "1e999999999", "1e20", "-1e20", "1_000", True):
            with self.subTest(raw=bad):
                with self.assertRaises(caps.CapsError):
                    caps.dollars_to_micro(bad, "amount")
        self.assertEqual(caps.dollars_to_micro("0", "amount"), 0)
        self.assertEqual(caps.dollars_to_micro("0.000001", "amount"), 1)
        self.assertEqual(caps.dollars_to_micro("12.345678", "amount"), 12_345_678)

    def test_loss_bps_rejects_oversized_digit_strings_as_caps_error(self):
        with self.assertRaises(caps.CapsError):
            caps._loss_bps({caps.CONVERT_LOSS_BPS: "9" * 5000})
        self.assertEqual(caps._loss_bps({caps.CONVERT_LOSS_BPS: "0" * 5000 + "250"}), 250)


if __name__ == "__main__":
    unittest.main()
