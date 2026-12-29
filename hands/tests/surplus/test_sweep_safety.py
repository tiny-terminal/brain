"""Regression tests for hands/lib/teeny_hands/surplus/sweep.py."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from teeny_hands import hand
from teeny_hands.surplus import sweep


class SurplusSweepSafetyTest(unittest.TestCase):
    def test_held_handles_malformed_shapes_and_rejects_bool_float_negative(self):
        for bad_bal in (
            None,
            "bad",
            {"evm": "bad"},
            {"evm": {"networks": []}},
            {"evm": {"networks": {"base": None}}},
            {"evm": {"networks": {"base": {"usdc": {"raw": True}}}}},
            {"evm": {"networks": {"base": {"usdc": {"raw": -10}}}}},
            {"evm": {"networks": {"base": {"usdc": {"raw": 2.5}}}}},
            {"evm": {"networks": {"base": {"usdc": {"raw": "١٢٣"}}}}},
        ):
            with self.subTest(balance=bad_bal):
                self.assertIsNone(sweep._held(bad_bal, "base", "USDC"))  # type: ignore[arg-type]
        self.assertEqual(sweep._held({"sol": {"raw": "2500000000"}}, "solana", "SOL"), 2_500_000_000)

    def test_payout_reports_unreadable_base_eth_accurately(self):
        found = SimpleNamespace(keep_base_micro=5_000_000, min_payout_micro=1_000_000, min_gas_wei=10**14, address="0x" + "1" * 40)
        bal = {"evm": {"networks": {"base": {"usdc": {"raw": "20000000"}}}}}
        with mock.patch.object(hand, "dry_run", return_value=True):
            res = sweep._payout(bal, found, SimpleNamespace(), lambda *_a, **_kw: {})
        self.assertEqual(res["outcome"], "refused")
        self.assertEqual(res["rule"], "gas")
        self.assertIn("could not be read", res["why"])

    def test_bridge_refuses_zero_convert_day_cap(self):
        found = SimpleNamespace(keep_sol_raw=100_000_000, min_bridge_raw=10_000_000, address="0x" + "1" * 40)
        the_caps = SimpleNamespace(convert_day_micro=0)
        bal = {"sol": {"raw": "500000000"}}
        with mock.patch.object(hand, "dry_run", return_value=True):
            res = sweep._bridge(bal, found, the_caps, lambda *_a, **_kw: {})
        self.assertEqual(res["outcome"], "refused")
        self.assertEqual(res["rule"], "caps")

    def test_runs_rejects_invalid_max_rows(self):
        for bad in (0, -1, 1001, True, False, "5"):
            with self.subTest(max_rows=bad):
                with self.assertRaises(hand.HandError):
                    sweep.runs(bad)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
