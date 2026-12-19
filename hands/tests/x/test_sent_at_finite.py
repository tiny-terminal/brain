"""A DM's sent time is a plain finite epoch, or unknown."""

from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.x import dms  # noqa: E402


class SentAtFiniteTest(unittest.TestCase):
    def test_an_ordinary_millisecond_count_reads_as_seconds(self):
        self.assertEqual(dms._sent_at({"created_at_msec": 1_800_000_000_000}), 1_800_000_000.0)
        self.assertEqual(dms._sent_at({"created_at_msec": 0}), 0.0)

    def test_an_unfinite_absurd_or_negative_count_is_unknown(self):
        for bad in (math.inf, -math.inf, math.nan, 10**400, -1, True, "1800000000000", None):
            self.assertIsNone(dms._sent_at({"created_at_msec": bad}), bad)
        self.assertIsNone(dms._sent_at({}))


if __name__ == "__main__":
    unittest.main()
