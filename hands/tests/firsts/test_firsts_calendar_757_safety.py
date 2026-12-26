"""Safety regression tests for teeny_hands.firsts.calendar (#757)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
LIB = HERE.parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands import hand, xpost  # noqa: E402
from teeny_hands.firsts import calendar  # noqa: E402

T0 = 1_789_369_200.0  # 2026-09-14T07:00:00Z


class FirstsCalendarSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("SAFETY_JUDGE=0\n", encoding="utf-8")
        (self.root / "brain" / "narrative").mkdir(parents=True)
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_numbers_catches_scientific_notation_negative_numbers_and_leading_decimals(self) -> None:
        with self.subTest("scientific_notation_not_split"):
            nums = calendar._numbers("100e100 followers on x")
            self.assertNotIn(100.0, nums)
            self.assertIn(1e102, nums)
        with self.subTest("negative_number_preserved"):
            self.assertEqual(calendar._numbers("-50 replies today"), {-50.0})
        with self.subTest("leading_decimal_preserved"):
            self.assertEqual(calendar._numbers("in .5 seconds"), {0.5})
        with self.subTest("date_and_slug_hyphens_remain_positive"):
            self.assertEqual(calendar._numbers("on 2026-09-14 in gen-3"), {2026.0, 9.0, 14.0, 3.0})

    def test_announce_rejects_non_string_targets_unknown_keys_and_surrogates_before_posting(self) -> None:
        bad_bodies = [
            {"text": "50 replies", "first": True},
            {"text": "50 replies", "first": ["fifty-replies"]},
            {"text": "100 followers", "round": 100},
            {"text": "100 followers", "first": "", "round": "x.followers:100"},
            {"text": "50 replies", "first": "fifty-replies", "extra": 1},
            {"text": "50 \ud800 replies", "first": "fifty-replies"},
        ]
        with mock.patch.object(xpost, "post") as post_mock:
            for body in bad_bodies:
                with self.subTest(body=repr(body)):
                    with self.assertRaises(hand.HandError):
                        calendar.announce(body)
            post_mock.assert_not_called()

    def test_rounds_due_skips_null_bad_dates_and_non_finite_stats_rows(self) -> None:
        conn = calendar.db()
        try:
            conn.execute("CREATE TABLE IF NOT EXISTS stats (date TEXT, source TEXT, metric TEXT, value REAL, at REAL)")
            rows = [
                (None, "x", "followers", 120.0),
                ("not-a-date", "x", "followers", 120.0),
                ("2026-02-99", "x", "followers", 120.0),
                ("2026-09-07", "x", "followers", 90.0),
                ("2026-09-14", "x", "followers", None),
                ("2026-09-14", "x", "followers", float("inf")),
                ("2026-09-14", "x", "followers", float("nan")),
                ("2026-09-07", "github", "stars", 95.0),
                ("2026-09-14", "github", "stars", 105.0),
            ]
            conn.executemany("INSERT INTO stats VALUES (?, ?, ?, ?, 0)", rows)
            due = calendar.rounds_due(conn, {})
        finally:
            conn.close()
        self.assertEqual([r["round"] for r in due], ["github.stars:100"])
        self.assertEqual((due[0]["was"], due[0]["value"]), (95, 105))

    def test_parse_marks_duplicate_ids_invalid_and_listing_handles_bad_utf8(self) -> None:
        dup_md = (
            "## fifty-replies\n- first: a\n- proof: L2.x_replies\n- verify: v\n\n"
            "## fifty-replies\n- first: b\n- proof: L2.x_replies\n- verify: v\n"
        )
        parsed = calendar.parse(dup_md)
        self.assertEqual(len(parsed), 2)
        self.assertNotIn("problem", parsed[0])
        self.assertIn("duplicate", parsed[1].get("problem", ""))

        (self.root / "brain" / "narrative" / "FIRSTS.md").write_bytes(b"\xff\xfebad")
        with self.assertRaises(hand.HandError):
            calendar.listing()
        with self.assertRaises(hand.HandError):
            calendar.due()


if __name__ == "__main__":
    unittest.main()
