"""VPS bill parsing and payable-gate regression tests."""

from __future__ import annotations

import datetime as dt
import unittest

from wallet.support import VENDOR, Scratch  # first: it puts hands/lib on sys.path
from teeny_hands import hand
from teeny_hands.vps import bills
from teeny_hands.wallet import reads, store


class VpsBillsTimezoneTest(Scratch):
    settings = {"WALLET_CLUSTER": "mainnet", "VPS_PAY_BILLS": "1"}

    def setUp(self) -> None:
        super().setUp()
        reads.vendors_add("eqvps", VENDOR, "their USDC address")

    def invoice(self, invoice="INV-1", usd="24", due="2026-09-15", pay_to=VENDOR):
        return bills.add("eqvps", invoice, usd, "solana", pay_to, due, None)

    def rows(self):
        return bills.listing()["invoices"]

    def test_vps_due_timezone_and_boundary_convert_to_utc(self):
        self.invoice(invoice="INV-VPS-TZ", due="2026-09-15T05:00:00+05:00")
        row = next(r for r in self.rows() if r["invoice"] == "INV-VPS-TZ")
        expected = dt.datetime(2026, 9, 15, 0, 0, tzinfo=dt.timezone.utc).timestamp()
        self.assertEqual(row["due_at"], expected)
        boundary_due = "0001-01-01T00:00:00+01:00"
        self.invoice(invoice="INV-VPS-BOUNDARY", due=boundary_due)
        boundary_row = next(r for r in self.rows() if r["invoice"] == "INV-VPS-BOUNDARY")
        self.assertEqual(boundary_row["due_at"], dt.datetime.fromisoformat(boundary_due).timestamp())

    def test_vps_non_string_bill_inputs_and_bool_raw_are_refused(self):
        for bad in ({"invoice": 123}, {"due": None}, {"pay_to": None}):
            with self.assertRaises(hand.Refused):
                self.invoice(**bad)
        self.invoice(invoice="INV-VPS-1MICRO", usd="0.000001")
        conn = store.db()
        try:
            with self.assertRaises(hand.Refused) as no_ref:
                bills.payable(conn, None, VENDOR, "solana", "USDC", 24_000_000)  # type: ignore[arg-type]
            self.assertEqual(no_ref.exception.detail["rule"], "bill")
            with self.assertRaises(hand.Refused) as no_bool:
                bills.payable(conn, "vps:eqvps:INV-VPS-1MICRO", VENDOR, "solana", "USDC", True)  # type: ignore[arg-type]
            self.assertEqual(no_bool.exception.detail["rule"], "bill_amount")
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
