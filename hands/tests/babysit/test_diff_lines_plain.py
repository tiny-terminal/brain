"""A diff line count is a plain non-negative count, or too large to judge."""

from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.babysit import audit  # noqa: E402


class DiffLinesPlainTest(unittest.TestCase):
    def test_plain_counts_add_up(self):
        files = [{"additions": 3, "deletions": 2}, {"additions": 0}, {}]
        self.assertEqual(audit._diff_lines(files, 3000), 5)

    def test_a_negative_or_unfinite_count_cannot_shrink_the_diff(self):
        for bad in (-100_000, math.inf, math.nan, True, "5", 1.5):
            files = [{"additions": 10, "deletions": bad}]
            self.assertEqual(audit._diff_lines(files, 3000), 3001, bad)


if __name__ == "__main__":
    unittest.main()
