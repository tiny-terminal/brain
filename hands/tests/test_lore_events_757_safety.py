"""Safety regression tests for teeny_hands.lore.events (#757)."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands import hand  # noqa: E402
from teeny_hands.lore import events  # noqa: E402

T0 = 1_789_369_200.0  # 2026-09-14T07:00:00Z
DAY = 86400.0


class LoreEventsSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("SAFETY_JUDGE=0\n", encoding="utf-8")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        os.environ.pop("OPENHUMAN_WORKSPACE", None)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_when_and_generations_reject_booleans_overflows_non_finite_and_bad_chronicle_utf8(self) -> None:
        for bad_ts in (True, False, 10**400, -(10**400), float("nan"), float("inf"), -float("inf"), 1e20):
            with self.subTest(bad_ts=repr(bad_ts)):
                self.assertIsNone(events._when(bad_ts))

        self.assertEqual(events._when("2026-09-14T07:00:00"), T0)

        archive_path = self.root / "state" / "evolve" / "archive.jsonl"
        archive_path.parent.mkdir(parents=True, exist_ok=True)
        rows = [
            {"id": "bool_gen", "gen": True, "merged_at": T0 - 60},
            {"id": "neg_gen", "gen": -1, "merged_at": T0 - 60},
            {"id": "bool_ts", "gen": 2, "merged_at": True},
            {"id": "good_gen", "gen": 3, "title": "clean merge", "merged_at": T0 - 60},
        ]
        archive_path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

        chronicle_page = self.root / "brain" / "narrative" / "chronicle" / "gen-3.md"
        chronicle_page.parent.mkdir(parents=True, exist_ok=True)
        chronicle_page.write_bytes(b"\xff\xfecorrupt utf8")

        got = events.generations(T0 - DAY)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["id"], "good_gen")
        self.assertEqual(got[0]["gen"], 3)
        self.assertIsNone(got[0]["chronicle"])

    def test_bounties_and_merged_prs_skip_corrupt_rows_without_failing_source(self) -> None:
        db_path = self.root / "state" / "hands.db"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(db_path)
        try:
            conn.execute("CREATE TABLE bounties (id INTEGER PRIMARY KEY, title TEXT, status TEXT, paid_at REAL)")
            conn.execute("INSERT INTO bounties VALUES (1, 'corrupt text ts', 'paid', 'not-a-float')")
            conn.execute("INSERT INTO bounties VALUES (2, 'overflow ts', 'paid', 1e99)")
            conn.execute("INSERT INTO bounties VALUES (3, 'valid bounty', 'paid', ?)", (T0 - 120,))
            conn.commit()
        finally:
            conn.close()

        bounties = events.bounties_paid(T0 - DAY)
        self.assertEqual(len(bounties), 1)
        self.assertEqual(bounties[0]["bounty_id"], 3)

        malformed_gh = {
            "merged": [
                None,
                "not-a-dict",
                {"repo": 123, "number": 1},
                {"repo": "noslash", "number": 2},
                {"repo": "/missing-owner", "number": 3},
                {"repo": "other/tool", "number": 5, "title": "fix bug", "merged_at": "2026-09-14T06:55:00Z"},
            ]
        }
        with mock.patch("teeny_hands.gh.reads.activity", return_value=malformed_gh), \
                mock.patch("teeny_hands.gh.client.is_own", return_value=False):
            prs = events.merged_prs(1)
        self.assertEqual(len(prs), 1)
        self.assertEqual((prs[0]["repo"], prs[0]["number"]), ("other/tool", 5))

        with mock.patch("teeny_hands.gh.reads.activity", return_value=None), \
                mock.patch("teeny_hands.gh.client.is_own", return_value=False):
            self.assertEqual(events.merged_prs(1), [])

    def test_recent_validates_days_bounds_and_rejects_bool(self) -> None:
        for bad_days in (True, False, 0, -1, 15, 10**20, "1"):
            with self.subTest(bad_days=repr(bad_days)):
                with self.assertRaises(hand.HandError):
                    events.recent(bad_days)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
