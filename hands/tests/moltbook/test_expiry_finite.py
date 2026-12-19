"""A challenge with an unfinite expiry still ends, never waits forever."""

from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.moltbook import expiry  # noqa: E402

NOW = 1_800_000_000.0


class ExpiryFiniteTest(unittest.TestCase):
    def test_a_plausible_expiry_and_the_recorded_fallback_read(self):
        row = {"expires_at": "2027-01-15T08:00:00Z", "at": NOW - 600}
        self.assertGreater(expiry._ends(row, NOW), NOW)
        row = {"expires_at": None, "at": NOW - 600}
        self.assertEqual(expiry._ends(row, NOW), NOW - 600 + expiry.CHALLENGE_SECS)

    def test_an_unfinite_or_absurd_time_ends_long_past(self):
        for at in (math.inf, -math.inf, math.nan, 10**30, -1, True, "soon"):
            row = {"expires_at": None, "at": at}
            self.assertEqual(expiry._ends(row, NOW), 0.0, at)
        for expires_at in (math.inf, -math.inf, math.nan, 10**400):
            row = {"expires_at": expires_at, "at": math.nan}
            self.assertEqual(expiry._ends(row, NOW), 0.0, expires_at)
            row = {"expires_at": expires_at, "at": NOW - 600}
            self.assertEqual(expiry._ends(row, NOW), NOW - 600 + expiry.CHALLENGE_SECS, expires_at)
        row = {"expires_at": None, "at": 10**400}
        self.assertEqual(expiry._ends(row, NOW), 0.0)
        row = {"expires_at": "9999-12-31T23:59:59Z", "at": math.nan}
        self.assertEqual(expiry._ends(row, NOW), 0.0)


if __name__ == "__main__":
    unittest.main()
