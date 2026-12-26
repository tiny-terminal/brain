"""Regression tests for hands/lib/teeny_hands/bounty/store.py."""

from __future__ import annotations

import math
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

LIB = Path(__file__).resolve().parents[2] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands import hand  # noqa: E402
from teeny_hands.bounty import store  # noqa: E402


class BountyStoreSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(store.SCHEMA)

    def tearDown(self) -> None:
        self.conn.close()

    def _insert_claimed(self, prize_raw: int = 1, public_at: float = 1000.0) -> None:
        self.conn.execute(
            "INSERT INTO bounties (id, created_at, title, rules, prize_raw, deadline, channels, status,"
            " winner_entry_id, public_at, claim_address)"
            " VALUES (1, 100.0, 't', 'r', ?, 500.0, 'x', 'claimed', 1, ?, 'Addr1')",
            (prize_raw, public_at),
        )

    def test_payable_rejects_non_string_ref_and_bool_float_raw(self):
        self._insert_claimed(prize_raw=1, public_at=1000.0)
        with mock.patch.object(hand, "now", return_value=100_000.0):
            for bad_ref in (1, ["1"], None, "0", "01", "١"):
                with self.subTest(ref=bad_ref):
                    with self.assertRaises(hand.Refused) as ctx:
                        store.payable(self.conn, bad_ref, "Addr1", "USDC", 1)  # type: ignore[arg-type]
                    self.assertEqual(ctx.exception.detail["rule"], "bounty")

            for bad_raw in (True, False, 1.0, "1"):
                with self.subTest(raw=bad_raw):
                    with self.assertRaises(hand.Refused) as ctx:
                        store.payable(self.conn, "1", "Addr1", "USDC", bad_raw)  # type: ignore[arg-type]
                    self.assertEqual(ctx.exception.detail["rule"], "prize")

            self.assertEqual(store.payable(self.conn, "1", "Addr1", "USDC", 1)["bounty_id"], 1)

    def test_payable_handles_missing_bounties_table_and_reraises_other_operational_errors(self):
        bare = sqlite3.connect(":memory:")
        bare.row_factory = sqlite3.Row
        try:
            with self.assertRaises(hand.Refused) as ctx:
                store.payable(bare, "1", "Addr1", "USDC", 1)
            self.assertEqual(ctx.exception.detail["rule"], "bounty")
        finally:
            bare.close()

        with mock.patch.object(store, "get", side_effect=sqlite3.OperationalError("database is locked")):
            with self.assertRaisesRegex(sqlite3.OperationalError, "database is locked"):
                store.payable(self.conn, "1", "Addr1", "USDC", 1)

    def test_payable_blocks_non_finite_public_at_bypass(self):
        for bad_ts in (math.nan, math.inf, -math.inf, True):
            with self.subTest(public_at=bad_ts):
                fake_row = {
                    "id": 1,
                    "title": "t",
                    "status": "claimed",
                    "payment_id": None,
                    "winner_entry_id": 1,
                    "public_at": bad_ts,
                    "claim_address": "Addr1",
                    "prize_raw": 5,
                }
                with (
                    mock.patch.object(store, "get", return_value=fake_row),
                    mock.patch.object(hand, "now", return_value=100_000.0),
                ):
                    with self.assertRaises(hand.Refused) as ctx:
                        store.payable(self.conn, "1", "Addr1", "USDC", 5)
                    self.assertEqual(ctx.exception.detail["rule"], "bounty")

    def test_tag_and_get_reject_bool_and_non_positive_ids(self):
        for bad in (True, False, 0, -1, "1"):
            with self.subTest(bounty_id=bad):
                with self.assertRaises(hand.HandError):
                    store.tag(bad)  # type: ignore[arg-type]
                with self.assertRaises(hand.HandError):
                    store.tag_pattern(bad)  # type: ignore[arg-type]
                self.assertIsNone(store.get(self.conn, bad))  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
