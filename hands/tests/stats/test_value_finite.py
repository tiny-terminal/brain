"""A stored stat reads as a finite number, or as no number."""

from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.stats import collect  # noqa: E402


class StoredValueFiniteTest(unittest.TestCase):
    def test_an_ordinary_value_reads_and_an_unfinite_one_is_no_number(self):
        self.assertEqual(collect._value(42.0), 42)
        self.assertEqual(collect._value(4.5), 4.5)
        for bad in (math.inf, -math.inf, math.nan):
            self.assertIsNone(collect._value(bad), bad)


if __name__ == "__main__":
    unittest.main()
