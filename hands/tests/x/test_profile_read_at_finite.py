"""The cached profile's read time is a finite time, or the bio is unchecked."""

from __future__ import annotations

import math
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.x import profile  # noqa: E402

KEYS = {"X_API_KEY": "k", "X_API_SECRET": "s", "X_ACCESS_TOKEN": "t", "X_ACCESS_TOKEN_SECRET": "ts"}
NOW = 1_789_369_200.0


class ReadAtFiniteTest(unittest.TestCase):
    def check(self, read_at):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "hands.db"
            conn = sqlite3.connect(db)
            profile.remember(conn, "tinyterminal_", {"id": "1", "description": "automated account, run by @steven"}, read_at)
            conn.commit()
            conn.close()
            return profile.check(db, {**KEYS, "X_OPERATOR_HANDLE": "@steven"}, now=NOW)

    def test_a_fresh_read_passes_and_an_unfinite_one_warns(self):
        self.assertEqual(self.check(NOW - 3600)[0], "ok")
        for bad in (math.inf, math.nan):
            status, detail = self.check(bad)
            self.assertEqual(status, "warn", bad)
            self.assertIn("no readable read time", detail)


if __name__ == "__main__":
    unittest.main()
