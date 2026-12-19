"""A rent count reads by its significant digits, not its padding."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.rent import settings  # noqa: E402


class RentSettingsPlainCountTest(unittest.TestCase):
    def test_a_count_is_read_by_its_significant_digits(self):
        self.assertEqual(settings.load({"RENT_OPEN_MAX": "0" * 5000 + "3"}).open_max, 3)
        self.assertEqual(settings.load({"RENT_AUTO_ACCEPT_HOURS": "0" * 5000}).auto_accept_hours, 0)
        self.assertEqual(settings.load({"RENT_OPEN_MAX": "20"}).open_max, 20)
        with self.assertRaises(settings.SettingsError):
            settings.load({"RENT_OPEN_MAX": "9" * 5000})
        with self.assertRaises(settings.SettingsError):
            settings.load({"RENT_OPEN_MAX": "21"})


if __name__ == "__main__":
    unittest.main()
