"""A component's credit is counted from finite rows only."""

from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.world import score  # noqa: E402


class CreditFiniteTest(unittest.TestCase):
    def test_an_unfinite_row_is_skipped_not_averaged_in(self):
        comp = score.BY_NAME["attention"]
        clean = score.credit([("2026-09-07", 950.0), ("2026-09-09", 1050.0)], comp)
        for bad in (math.inf, math.nan, 10**400):
            got = score.credit(
                [("2026-09-07", 950.0), ("2026-09-08", bad), ("2026-09-09", 1050.0)], comp)
            self.assertEqual(got, clean, bad)


if __name__ == "__main__":
    unittest.main()
