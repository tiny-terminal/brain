"""A study's seconds are a finite total, or infinite and refused by range."""

from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1].parent
sys.path.insert(0, str(REPO / "bin" / "lib"))
from formats import remake as rf  # noqa: E402


class StudySecondsFiniteTest(unittest.TestCase):
    def total(self, seconds):
        rules = mock.Mock()
        rules.study_shots.return_value = [{"seconds": s} for s in seconds]
        with mock.patch.object(rf, "_remake_rules", return_value=rules):
            return rf.study_seconds({})

    def test_ordinary_seconds_add_up_and_unfinite_ones_make_the_total_infinite(self):
        self.assertEqual(self.total([2, 3.5, None, True]), 5.5)
        for bad in (10**400, math.inf, math.nan):
            self.assertEqual(self.total([2, bad]), math.inf, bad)


if __name__ == "__main__":
    unittest.main()
