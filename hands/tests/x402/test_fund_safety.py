"""Regression tests for hands/lib/teeny_hands/x402/fund.py."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from teeny_hands import hand
from teeny_hands.x402 import fund


class X402FundSafetyTest(unittest.TestCase):
    def test_held_handles_malformed_shapes_and_rejects_bool_float_negative(self):
        for bad_bal in (
            None,
            "bad",
            {"evm": "not-a-dict"},
            {"evm": {"networks": ["base"]}},
            {"evm": {"networks": {"base": "bad"}}},
            {"evm": {"networks": {"base": {"usdc": {"raw": True}}}}},
            {"evm": {"networks": {"base": {"usdc": {"raw": -100}}}}},
            {"evm": {"networks": {"base": {"usdc": {"raw": 1.5}}}}},
            {"evm": {"networks": {"base": {"usdc": {"raw": "١٢٣"}}}}},
        ):
            with self.subTest(balance=bad_bal):
                self.assertIsNone(fund._held(bad_bal, "base", "USDC"))  # type: ignore[arg-type]
        self.assertEqual(fund._held({"evm": {"networks": {"base": {"usdc": {"raw": "4200000"}}}}}, "base", "USDC"), 4_200_000)

    def test_pick_returns_none_for_non_positive_need_and_skips_zero_eth_price(self):
        found = SimpleNamespace(keep_sol_raw=100_000_000, keep_eth_micro=2_000_000)
        the_caps = SimpleNamespace(eth_usd_micro=0, sol_usd_micro=100_000_000)
        bal = {"evm": {"networks": {"base": {"eth": {"raw": str(10**18)}}}}}
        self.assertIsNone(fund._pick(bal, 0, found, the_caps))
        self.assertIsNone(fund._pick(bal, -100, found, the_caps))
        self.assertIsNone(fund._pick(bal, 5_000_000, found, the_caps))

    def test_runs_and_log_reject_invalid_max_rows(self):
        for bad in (0, -1, 1001, True, False, "5"):
            with self.subTest(max_rows=bad):
                with self.assertRaises(hand.HandError):
                    fund.runs(bad)  # type: ignore[arg-type]
                with self.assertRaises(hand.HandError):
                    fund.log(bad)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
