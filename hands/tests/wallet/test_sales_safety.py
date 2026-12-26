"""Regression tests for hands/lib/teeny_hands/wallet/sales.py."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from . import support

from teeny_hands import hand  # noqa: E402
from teeny_hands.wallet import sales  # noqa: E402


class WalletSalesSafetyTest(support.Scratch):
    def test_prices_wraps_missing_and_corrupt_toml_as_hand_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing.toml"
            with self.assertRaises(hand.HandError):
                sales.prices(missing)
            broken = Path(tmp) / "broken.toml"
            broken.write_text("prices = [not valid toml")
            with self.assertRaises(hand.HandError):
                sales.prices(broken)
            bad_shape = Path(tmp) / "bad_shape.toml"
            bad_shape.write_text('prices = "nope"\nrefunds = "nope"\n')
            with self.assertRaises(hand.HandError):
                sales.prices(bad_shape)

    def test_request_in_guards_types_ascii_zero_and_url_fragments(self):
        for bad in (123, ["request 1"], "request 0", "#0", "request ١٢", "request 1٢", "request ١2", "#1٢", "https://example.com/page#42", "item#12"):
            with self.subTest(memo=bad):
                self.assertIsNone(sales.request_in(bad))  # type: ignore[arg-type]
        self.assertEqual(sales.request_in("Request#44"), 44)
        self.assertEqual(sales.request_in("thanks (#9)"), 9)

    def test_match_succeeds_when_build_requests_table_does_not_exist(self):
        with mock.patch.object(hand, "flag", return_value=True), mock.patch.object(sales.accounts, "scan", return_value={}):
            res = sales.match()
        self.assertEqual(res, {"matched": [], "refunds_due": 0})

    def test_refundable_rejects_non_string_ref_non_ascii_digits_and_bool_raw(self):
        conn = sales.db()
        try:
            conn.execute(
                "INSERT INTO request_payments (request_id, inflow_id, signature, sender, amount_raw, at, status, updated_at)"
                " VALUES (1, 1, 'sig1', 'SenderAddr111111111111111111111111111111111', 1, 1000.0, 'refund_due', 1000.0)"
            )
            with mock.patch.object(hand, "flag", return_value=True):
                with self.assertRaises(hand.Refused) as ctx1:
                    sales.refundable(conn, 123, "SenderAddr111111111111111111111111111111111", "USDC", 1)  # type: ignore[arg-type]
                self.assertEqual(ctx1.exception.detail["rule"], "refund")

                with self.assertRaises(hand.Refused) as ctx2:
                    sales.refundable(conn, "request-payment:١", "SenderAddr111111111111111111111111111111111", "USDC", 1)
                self.assertEqual(ctx2.exception.detail["rule"], "refund")

                with self.assertRaises(hand.Refused) as ctx3:
                    sales.refundable(conn, "request-payment:1", "SenderAddr111111111111111111111111111111111", "USDC", True)  # type: ignore[arg-type]
                self.assertEqual(ctx3.exception.detail["rule"], "refund_amount")
        finally:
            conn.close()

    def test_match_reraises_non_missing_table_operational_error(self):
        real_tx = hand.transaction
        calls = {"n": 0}

        def flaky_tx(conn):
            calls["n"] += 1
            raise sqlite3.OperationalError("database is locked")

        with (
            mock.patch.object(hand, "flag", return_value=True),
            mock.patch.object(sales.accounts, "scan", return_value={}),
            mock.patch.object(hand, "transaction", side_effect=flaky_tx),
        ):
            with self.assertRaisesRegex(sqlite3.OperationalError, "database is locked"):
                sales.match()
        self.assertEqual(calls["n"], 1)

    def test_payments_rejects_invalid_max_rows(self):
        for bad in (0, -1, 1001, True, False, "10"):
            with self.subTest(max_rows=bad):
                with self.assertRaises(hand.HandError):
                    sales.payments(bad)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
