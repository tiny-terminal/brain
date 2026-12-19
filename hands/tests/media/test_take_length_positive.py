"""A take length is a positive number of seconds, or no length fits."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.media import skits  # noqa: E402


class TakeLengthPositiveTest(unittest.TestCase):
    def test_a_sold_length_under_one_second_fits_nothing(self):
        self.assertIsNone(skits.fit(10, 100, [-5, 0], None))
        self.assertEqual(skits.fit(10, 100, [-5, 4, 8], None), 8)

    def test_a_shot_asking_for_no_seconds_splits_to_nothing(self):
        self.assertEqual(skits.split(10, [5, 5]), [5, 5])
        self.assertEqual(skits.split(10, [0, 5]), [])
        self.assertEqual(skits.split(10, [-5, 15]), [])


if __name__ == "__main__":
    unittest.main()
