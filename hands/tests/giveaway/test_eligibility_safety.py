"""Regression tests for hands/lib/teeny_hands/giveaway/eligibility.py."""

from __future__ import annotations

import math
import unittest

from . import support

from teeny_hands import hand  # noqa: E402
from teeny_hands.giveaway import eligibility  # noqa: E402


class GiveawayEligibilitySafetyTest(support.Scratch):
    def test_local_reason_normalizes_own_handle_case_and_at_prefix(self):
        facts = eligibility.Facts(created_at=1_000_000.0, followers=100, follows=True)
        for handle, own in (
            ("teenydroid", "TeenyDroid"),
            ("@TeenyDroid", "teenydroid"),
            ("  @TEENYDROID ", " @teenydroid "),
        ):
            with self.subTest(handle=handle, own=own):
                entry = {"handle": handle, "held": False, "unscreened": False, "address": "addr"}
                self.assertEqual(
                    eligibility.local_reason(entry, own_handle=own, agent=False, duplicate=False, facts=facts, deadline=20_000_000.0),
                    eligibility.OWN,
                )

    def test_account_reason_blocks_non_finite_deadline_and_created_at(self):
        facts = eligibility.Facts(created_at=1_000_000.0, followers=100, follows=True)
        for bad_at in (math.nan, math.inf, -math.inf, True, "1000"):
            with self.subTest(at=bad_at):
                with self.assertRaises(hand.HandError):
                    eligibility.account_reason(facts, bad_at, final=False)  # type: ignore[arg-type]

        for bad_created in (math.nan, math.inf, -math.inf, True):
            with self.subTest(created_at=bad_created):
                bad_facts = eligibility.Facts(created_at=bad_created, followers=100, follows=True)  # type: ignore[arg-type]
                self.assertEqual(eligibility.account_reason(bad_facts, 20_000_000.0, final=False), eligibility.NO_AGE)

        bool_followers = eligibility.Facts(created_at=1_000_000.0, followers=True, follows=True)  # type: ignore[arg-type]
        self.assertEqual(eligibility.account_reason(bool_followers, 20_000_000.0, final=False), eligibility.FEW_FOLLOWERS)

    def test_addresses_content_words_and_epoch_handle_non_strings_and_whitespace(self):
        self.assertEqual(eligibility.addresses(123), set())
        self.assertEqual(eligibility.content_words(["not", "str"]), set())
        self.assertIsNotNone(eligibility.epoch(" 2025-01-01T00:00:00Z "))
        self.assertIsNone(eligibility.epoch("2025-01-01T00:00:00ZZ"))


if __name__ == "__main__":
    unittest.main()
