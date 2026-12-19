"""I leave an infinite audience number out of the pulse instead of showing it.

SQLite stores an infinite REAL happily, and a torn stats snapshot can carry
one. The pulse promises that a latest row that is not a number leaves its
metric out and an older one only its comparison; infinity is not a follower
count, and showing it would put `Infinity` (not JSON) in the pulse and a
NaN change beside a finite latest value.
"""

import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import pulse  # noqa: E402


class PulseAudience(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        env = mock.patch.dict(os.environ, {"TEENY_ROOT": str(self.root)})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(self.tmp.cleanup)
        state = self.root / "state"
        state.mkdir(parents=True)
        conn = sqlite3.connect(state / "hands.db")
        conn.execute("CREATE TABLE stats (source TEXT, metric TEXT, value REAL, date TEXT, at REAL)")
        conn.executemany(
            "INSERT INTO stats VALUES (?, ?, ?, ?, ?)",
            [
                ("x", "followers", float("inf"), "2026-11-30", 1_795_996_800),
                ("moltbook", "followers", 120, "2026-11-30", 1_795_996_800),
                ("moltbook", "followers", float("inf"), "2026-11-29", 1_795_910_400),
                ("moltbook", "followers", 100, "2026-11-23", 1_795_392_000),
                ("reddit", "karma", 7, "2026-11-30", 1_795_996_800),
            ],
        )
        conn.commit()
        conn.close()

    def test_an_infinite_latest_value_leaves_its_metric_out(self):
        got = {row["metric"]: row for row in pulse.audience()}
        self.assertNotIn("x.followers", got)
        self.assertEqual(got["reddit.karma"]["value"], 7)

    def test_an_infinite_older_value_only_loses_its_comparison(self):
        got = {row["metric"]: row for row in pulse.audience()}
        row = got["moltbook.followers"]
        self.assertEqual(row["value"], 120)
        self.assertIsNone(row["day_before"])
        self.assertIsNone(row["change_1d"])
        self.assertEqual(row["week_before"], 100)
        self.assertEqual(row["change_7d"], 20)


if __name__ == "__main__":
    unittest.main()
