"""Regression tests for hands/wallet/senses.py Decimal bounds, base64, and malformed RPC safety."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

_TESTS = Path(__file__).resolve().parents[1]
_LIB = _TESTS.parent / "lib"
for _p in (str(_LIB), str(_TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from wallet.support import TINY, Scratch  # noqa: E402
from teeny_hands import hand  # noqa: E402
from teeny_hands.wallet import reads, senses  # noqa: E402


class SensesSafetyTest(Scratch):
    settings = {"WALLET_CLUSTER": "mainnet", "WALLET_WATCH": "1"}

    def test_dust_floors_rejects_huge_exponents_and_oversized_strings(self):
        for bad in ("1e9999999", "1E500", "1" * 65, "NaN", "Infinity"):
            self.configure(WALLET_DUST_SOL=bad)
            with self.assertRaises(hand.Refused, msg=repr(bad)) as caught:
                senses.dust_floors()
            self.assertEqual(caught.exception.detail.get("rule"), "dust")
        for blank in ("", "   "):
            with mock.patch.object(hand, "setting", return_value=blank):
                with self.assertRaises(hand.Refused, msg=repr(blank)) as caught2:
                    senses.dust_floors()
                self.assertEqual(caught2.exception.detail.get("rule"), "dust")

    def test_deposit_text_rejects_unknown_category_and_missing_fields(self):
        with self.assertRaises(hand.HandError):
            senses.deposit_text({"category": "unknown", "amount": "1", "asset": "SOL", "url": "https://x"})
        with self.assertRaises(hand.HandError):
            senses.deposit_text({"category": "tip", "amount": None, "asset": "SOL", "url": "https://x"})
        with self.assertRaises(hand.HandError):
            senses.deposit_text("not-a-dict")  # type: ignore[arg-type]

    def test_holders_rejects_non_ascii_base64_and_malformed_account_shapes(self):
        for bad_response in (
            [{"account": {"data": ["\u00e9\u00e9\u00e9\u00e9", "base64"]}}],
            [{"account": {"data": "not-a-list"}}],
            ["not-a-dict"],
            [{"account": {"data": []}}],
        ):
            self.chain.answers["getProgramAccounts"] = bad_response
            with self.assertRaises(hand.HandError, msg=repr(bad_response)):
                senses._holders_of("mainnet", senses.TOKEN_PROGRAM, TINY)

    def test_daily_handles_malformed_tiny_read_without_crashing(self):
        self.chain.answers["getProgramAccounts"] = []
        with mock.patch.object(reads, "tiny", return_value={"amount": 1.0, "raw": True, "decimals": 6, "cluster": "mainnet", "mint": TINY}):
            out = senses.daily()
        self.assertIn("balance_error", out)
        self.assertTrue(out["filed"])


if __name__ == "__main__":
    unittest.main()
