"""Surplus settings validation: zero-address refusal and off-mode rail-target check."""

from __future__ import annotations

import unittest

from teeny_hands.surplus import settings


class SurplusSettingsTest(unittest.TestCase):
    def test_refuses_zero_burn_address(self):
        zero = "0x" + "0" * 40
        with self.assertRaises(settings.SettingsError):
            settings.load({"SURPLUS_SWEEP": "1", "SURPLUS_ADDRESS": zero})
        with self.assertRaises(settings.SettingsError):
            settings.check({"SURPLUS_SWEEP": "0", "SURPLUS_ADDRESS": zero})

    def test_check_catches_keep_base_below_x402_target_even_when_off(self):
        env = {
            "SURPLUS_SWEEP": "0",
            "SURPLUS_KEEP_BASE_USD": "10",
            "X402_FUND": "1",
            "X402_FUND_FLOOR_USD": "5",
            "X402_FUND_TARGET_USD": "20",
            "X402_FUND_MAX_PER_DAY_USD": "50",
        }
        with self.assertRaises(settings.SettingsError):
            settings.check(env)
        env["SURPLUS_KEEP_BASE_USD"] = "20"
        self.assertEqual(settings.check(env), "surplus sweep off")


if __name__ == "__main__":
    unittest.main()
