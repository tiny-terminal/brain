"""A test count in a job's output reads plainly, not as int() would crash."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.build import verify  # noqa: E402


class VerifySummaryPlainTest(unittest.TestCase):
    def test_a_summary_count_is_read_plainly(self):
        self.assertEqual(verify._ran("Ran 5 tests in 0.1s"), 5)
        self.assertEqual(verify._ran("Ran 0005 tests in 0.1s"), 5)
        self.assertEqual(verify._ran("Ran " + "0" * 5000 + "5 tests in 0.1s"), 5)
        self.assertEqual(verify._ran("Ran 1 test in 0.1s\nRan 7 tests in 0.2s"), 7)
        self.assertEqual(verify._ran("no summary"), 0)

    def test_an_absurd_or_unplain_count_reads_as_none(self):
        self.assertEqual(verify._ran("Ran " + "9" * 5000 + " tests in 0.1s"), 0)
        self.assertEqual(verify._ran("Ran \u0665 tests in 0.1s"), 0)


if __name__ == "__main__":
    unittest.main()
