"""Regression tests for hands/wallet/store.py safety and validation."""

from __future__ import annotations

import math
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

_TESTS = Path(__file__).resolve().parents[1]
_LIB = _TESTS.parent / "lib"
for _p in (str(_LIB), str(_TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from wallet.support import Scratch  # noqa: E402
from teeny_hands import hand  # noqa: E402
from teeny_hands.wallet import store  # noqa: E402


class WalletStoreSafetyTest(Scratch):
    def test_since_rejects_nan_inf_bool_and_non_numeric_cap_bypass(self):
        conn = store.db()
        try:
            store.insert_pending(
                conn, cluster="mainnet", asset="USDC", amount_raw=5_000_000,
                usd_micro=5_000_000, to_address="0xabc123", purpose="vendor", ref="r1", chain="base",
            )
            for fn in (store.spent_since, store.bought_since, store.converted_since, store.x402_since):
                for bad in (math.nan, math.inf, -math.inf, True, False, "0", None):
                    with self.assertRaises(hand.HandError, msg=f"{fn.__name__}({bad!r})"):
                        fn(conn, bad)  # type: ignore[arg-type]
            for bad_addr in ("", "   ", 123):
                with self.assertRaises(hand.HandError):
                    store.spent_since(conn, 0.0, to_address=bad_addr)  # type: ignore[arg-type]
        finally:
            conn.close()

    def test_insert_buy_and_insert_row_enforce_column_allowlists_and_statuses(self):
        conn = store.db()
        try:
            with self.assertRaises(hand.HandError):
                store.insert_buy(conn, status="skipped", **{"id) VALUES (1); --": 1})
            with self.assertRaises(hand.HandError):
                store.insert_row(conn, "wallet_conversions", **{"bad_col": 1})
            with self.assertRaises(hand.HandError):
                store.insert_row(conn, "x402_requests", host="h", url="https://h", max_micro=10, status="bogus")
            with self.assertRaises(hand.HandError):
                store.insert_row(
                    conn, "wallet_conversions", kind="swap", from_chain="solana", from_asset="USDC",
                    amount_raw="100", usd_micro=100, to_chain="solana", to_asset="SOL", status="bogus",
                )
        finally:
            conn.close()

    def test_updates_reject_empty_fields_and_invalid_row_status(self):
        conn = store.db()
        try:
            pid = store.insert_pending(
                conn, cluster="mainnet", asset="SOL", amount_raw=1000, usd_micro=100,
                to_address="addr1", purpose="vendor", ref="ref1",
            )
            with self.assertRaises(hand.HandError):
                store.update(conn, pid)
            with self.assertRaises(hand.HandError):
                store.update_buy(conn, 1)
            rid = store.insert_row(conn, "x402_requests", host="example.com", url="https://example.com", max_micro=100)
            with self.assertRaises(hand.HandError):
                store.update_row(conn, "x402_requests", rid)
            with self.assertRaises(hand.HandError):
                store.update_row(conn, "x402_requests", rid, status="bogus")
            with self.assertRaises(hand.HandError):
                store.update_row(conn, "no_such_table", rid, status="paid")
            store.update_row(conn, "x402_requests", rid, status="paid", usd_micro=50)
            self.assertEqual(store.x402_since(conn, 0.0), 50)
        finally:
            conn.close()

    def test_insert_pending_rejects_bool_non_positive_and_invalid_fields(self):
        conn = store.db()
        try:
            base = dict(cluster="mainnet", asset="USDC", amount_raw=100, usd_micro=100,
                        to_address="addr1", purpose="vendor", ref="r1", chain="solana")
            for overrides in (
                {"amount_raw": True},
                {"amount_raw": 0},
                {"amount_raw": -5},
                {"amount_raw": 1.5},
                {"usd_micro": True},
                {"usd_micro": -1},
                {"asset": "BTC"},
                {"purpose": "other"},
                {"to_address": ""},
                {"ref": "   "},
                {"cluster": None},
                {"chain": ""},
            ):
                with self.assertRaises(hand.HandError, msg=repr(overrides)):
                    store.insert_pending(conn, **{**base, **overrides})  # type: ignore[arg-type]
        finally:
            conn.close()

    def test_vendor_by_address_handles_non_string_and_empty_inputs(self):
        conn = store.db()
        try:
            self.assertIsNone(store.vendor_by_address(conn, ""))
            self.assertIsNone(store.vendor_by_address(conn, "   "))
            self.assertIsNone(store.vendor_by_address(conn, None))  # type: ignore[arg-type]
            self.assertIsNone(store.vendor_by_address(conn, 12345))  # type: ignore[arg-type]
            self.assertIsNone(store.vendor_by_address(conn, "0xabc", chain=123))  # type: ignore[arg-type]
        finally:
            conn.close()

    def test_db_closes_connection_when_migration_fails(self):
        closed = []
        real_open = hand.open_db

        class TrackingConn:
            def __init__(self, inner):
                self._inner = inner

            def close(self):
                closed.append(True)
                self._inner.close()

            def __getattr__(self, name):
                return getattr(self._inner, name)

        def fake_open(schema):
            return TrackingConn(real_open(schema))

        with mock.patch.object(hand, "open_db", side_effect=fake_open),              mock.patch.object(store, "_migrate", side_effect=sqlite3.OperationalError("database is locked")),              mock.patch.object(store.time, "sleep"):
            with self.assertRaises(sqlite3.OperationalError):
                store.db()
        self.assertEqual(len(closed), 20)


if __name__ == "__main__":
    unittest.main()
