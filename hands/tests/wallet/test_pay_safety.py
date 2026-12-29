"""Regression tests for hands/lib/teeny_hands/wallet/pay.py."""

from __future__ import annotations

import unittest

from . import support

from teeny_hands import hand  # noqa: E402
from teeny_hands.wallet import pay, reads  # noqa: E402

STRANGER = "8" * 44


class WalletPaySafetyTest(support.Scratch):
    def test_amount_raw_rejects_underflow_huge_exponents_and_underscores(self):
        for bad in ("1e-999999999", "1e1000000", "1e50", "1_000", "0." + "0" * 80 + "1", "NaN", "Infinity", True):
            with self.subTest(value=bad):
                with self.assertRaises(hand.Refused) as ctx:
                    pay.amount_raw(bad, "USDC")
                self.assertEqual(ctx.exception.detail["rule"], "amount")
        self.assertEqual(pay.amount_raw("1.25", "USDC"), 1_250_000)

    def test_parse_rejects_non_string_chain_asset_and_mint(self):
        base_body = {"to": STRANGER, "amount_usdc": "1", "purpose": "vendor", "ref": "r1"}
        for field, bad_val, rule in (
            ("chain", ["solana"], "chain"),
            ("chain", True, "chain"),
            ("asset", ["USDC"], "asset"),
            ("mint", 12345, "asset"),
        ):
            with self.subTest(field=field, val=bad_val):
                with self.assertRaises(hand.Refused) as ctx:
                    pay.parse({**base_body, field: bad_val}, "mainnet")
                self.assertEqual(ctx.exception.detail["rule"], rule)

    def test_native_balance_rejects_bool_negative_float_and_non_ascii_digits(self):
        for bad_raw in (True, False, -5, 1.5, "١٢٣", "not-a-number", "9" * 5000):
            with self.subTest(raw=bad_raw):
                fake_core = lambda _m, _p=None, **_kw: [{"chain": "solana", "providerStatus": "ready", "raw": bad_raw}]
                with self.assertRaises(hand.HandError):
                    pay.native_balance(fake_core, "solana")
        ok_core = lambda _m, _p=None, **_kw: [{"chain": "solana", "providerStatus": "ready", "raw": "500000000"}]
        self.assertEqual(pay.native_balance(ok_core, "solana"), 500_000_000)

    def test_send_rejects_non_string_or_blank_quote_id_and_blank_signature(self):
        reads.vendors_add("v1", STRANGER, "test vendor")
        self.core.answers["openhuman.wallet_prepare_transfer"] = lambda p: {
            "quoteId": "   ",
            "toAddress": STRANGER,
            "amountRaw": p["amountRaw"],
            "assetSymbol": "USDC",
        }
        with self.assertRaises(hand.Refused) as ctx:
            pay.pay({"to": STRANGER, "amount_usdc": "1", "purpose": "vendor", "ref": "ref-blank-qid"})
        self.assertEqual(ctx.exception.detail["rule"], "quote")
        self.assertIn("quoteId", ctx.exception.detail["fields"])

        self.core.answers["openhuman.wallet_prepare_transfer"] = lambda p: {
            "quoteId": True,
            "toAddress": STRANGER,
            "amountRaw": p["amountRaw"],
            "assetSymbol": "USDC",
        }
        with self.assertRaises(hand.Refused) as ctx:
            pay.pay({"to": STRANGER, "amount_usdc": "1", "purpose": "vendor", "ref": "ref-bool-qid"})
        self.assertEqual(ctx.exception.detail["rule"], "quote")
        self.assertIn("quoteId", ctx.exception.detail["fields"])

        self.core.answers["openhuman.wallet_prepare_transfer"] = lambda p: {
            "quoteId": "q-ok",
            "toAddress": STRANGER,
            "amountRaw": p["amountRaw"],
            "assetSymbol": "USDC",
        }
        self.core.answers["openhuman.wallet_execute_prepared"] = lambda _p: {"transactionHash": "   "}
        with self.assertRaises(hand.HandError):
            pay.pay({"to": STRANGER, "amount_usdc": "1", "purpose": "vendor", "ref": "ref-blank-sig"})


if __name__ == "__main__":
    unittest.main()
