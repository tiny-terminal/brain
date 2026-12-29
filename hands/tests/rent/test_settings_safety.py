"""Safety and boundary tests for teeny_hands.rent.settings."""

from __future__ import annotations

from decimal import Decimal
import unittest

from teeny_hands.rent import settings


class RentSettingsSafetyTest(unittest.TestCase):
    def test_numeric_zero_turns_off_switches_instead_of_silently_lifting_to_defaults(self) -> None:
        for zero_val in (0, 0.0, Decimal("0")):
            with self.subTest(zero_val=repr(zero_val)):
                day_off = settings.load({"RENT_MAX_PER_DAY_USD": zero_val})
                self.assertEqual(day_off.per_day_cents, 0)
                self.assertFalse(day_off.on)
                self.assertEqual(settings.off_switch(day_off), "RENT_MAX_PER_DAY_USD")

                month_off = settings.load({"RENT_MAX_PER_MONTH_USD": zero_val})
                self.assertEqual(month_off.per_month_cents, 0)
                self.assertFalse(month_off.on)
                self.assertEqual(settings.off_switch(month_off), "RENT_MAX_PER_MONTH_USD")

                no_auto = settings.load({"RENT_AUTO_ACCEPT_HOURS": 0})
                self.assertEqual(no_auto.auto_accept_hours, 0)

    def test_booleans_and_non_mappings_are_rejected_never_defaulted(self) -> None:
        with self.assertRaises(settings.SettingsError):
            settings.load(None)  # type: ignore[arg-type]
        for key in settings.KEYS:
            for flag in (True, False):
                with self.subTest(key=key, flag=flag):
                    with self.assertRaises(settings.SettingsError):
                        settings.load({key: flag})

    def test_underscores_huge_numbers_non_finite_and_negative_zero_are_rejected(self) -> None:
        # Python's Decimal("2_0") == 20 and int("1_0") == 10 would otherwise lift a typo 10x.
        bad_cases = [
            {"RENT_MAX_PER_BOUNTY_USD": "2_0"},
            {"RENT_MAX_PER_DAY_USD": "1_00"},
            {"RENT_MAX_PER_DAY_USD": "-0"},
            {"RENT_MAX_PER_DAY_USD": "-0.00"},
            {"RENT_MAX_PER_DAY_USD": "NaN"},
            {"RENT_MAX_PER_DAY_USD": "Infinity"},
            {"RENT_MAX_PER_DAY_USD": "1e310"},
            {"RENT_MAX_PER_MONTH_USD": "9e450"},
            {"RENT_OPEN_MAX": "1_0"},
            {"RENT_OPEN_MAX": "9" * 5000},
            {"RENT_AUTO_ACCEPT_HOURS": "-0"},
            {"RENT_MAX_PER_BOUNTY_USD": "20\ud800"},
            {"RENT_MAX_PER_BOUNTY_USD": "20\x00"},
        ]
        for env in bad_cases:
            with self.subTest(env={k: repr(v)[:30] for k, v in env.items()}):
                with self.assertRaises(settings.SettingsError):
                    settings.load(env)

    def test_cross_cap_check_still_holds_when_the_other_off_switch_is_zero(self) -> None:
        with self.assertRaises(settings.SettingsError) as ctx_month:
            settings.load({
                "RENT_MAX_PER_DAY_USD": "0",
                "RENT_MAX_PER_BOUNTY_USD": "100",
                "RENT_MAX_PER_MONTH_USD": "50",
            })
        self.assertIn("RENT_MAX_PER_MONTH_USD", str(ctx_month.exception))

        with self.assertRaises(settings.SettingsError) as ctx_day:
            settings.load({
                "RENT_MAX_PER_MONTH_USD": "0",
                "RENT_MAX_PER_BOUNTY_USD": "100",
                "RENT_MAX_PER_DAY_USD": "50",
            })
        self.assertIn("RENT_MAX_PER_DAY_USD", str(ctx_day.exception))

    def test_off_switch_and_api_key_hygiene_in_check(self) -> None:
        active = settings.load({})
        with self.assertRaises(settings.SettingsError):
            settings.off_switch(active)

        for bad_key in ("rah_abc def", "rah_abc\n123", "rah_abc\ud800", "rah_abc\x00"):
            with self.subTest(bad_key=repr(bad_key)):
                with self.assertRaises(settings.SettingsError):
                    settings.check({"RENTAHUMAN_API_KEY": bad_key})


if __name__ == "__main__":
    unittest.main()
