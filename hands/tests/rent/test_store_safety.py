"""Regression tests for hands/lib/teeny_hands/rent/store.py."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[2] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from . import support  # noqa: E402

from teeny_hands import hand  # noqa: E402
from teeny_hands.rent import store  # noqa: E402


class RentStoreSafetyTest(support.Scratch):
    def setUp(self) -> None:
        super().setUp()
        self.conn = store.db()
        self.job_id = store.insert(self.conn, "posted", "job 1", {"title": "job 1"}, 500, 550)

    def tearDown(self) -> None:
        self.conn.close()
        super().tearDown()

    def test_need_rejects_bool_float_non_ascii_and_huge_digit_strings(self):
        for bad in (True, False, 1.0, 1.9, 0, -1, "0", "01", "١", "9" * 5000):
            with self.subTest(job_id=bad):
                with self.assertRaises(hand.Refused):
                    store.need(self.conn, bad)
        self.assertEqual(store.need(self.conn, str(self.job_id))["id"], self.job_id)

    def test_update_rejects_unknown_columns(self):
        with self.assertRaises(hand.HandError):
            store.update(self.conn, self.job_id, **{"status = 'paid' WHERE 1=1 --": "x"})
        with self.assertRaises(hand.HandError):
            store.update(self.conn, self.job_id, unknown_col="x")

    def test_charge_rejects_negative_bool_and_float_cents(self):
        for bad in (-100, True, False, 1.5, "100"):
            with self.subTest(cents=bad):
                with self.assertRaises(hand.HandError):
                    store.charge(self.conn, self.job_id, "ref-1", bad)  # type: ignore[arg-type]

    def test_listing_bounds_limit_and_validates_status_and_open_jobs(self):
        for bad_limit in (0, -1, 1001, True, False, "10"):
            with self.subTest(limit=bad_limit):
                with self.assertRaises(hand.HandError):
                    store.listing(self.conn, None, bad_limit)  # type: ignore[arg-type]
        with self.assertRaises(hand.HandError):
            store.listing(self.conn, 123, 10)  # type: ignore[arg-type]
        self.assertEqual(store.open_jobs(self.conn, ()), [])
        with self.assertRaises(hand.HandError):
            store.open_jobs(self.conn, [123])  # type: ignore[list-item]


if __name__ == "__main__":
    unittest.main()
