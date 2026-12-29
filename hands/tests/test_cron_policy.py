"""bin/lib/cron_policy.py: _field() treats explicit /1 steps on a numeric
start (like 0/1 or 5/1) as stepping through the end of the field."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_HANDS_DIR = next(p for p in Path(__file__).resolve().parents if p.name == "hands")
_REPO = _HANDS_DIR.parent
sys.path.insert(0, str(_REPO / "bin" / "lib"))

import cron_policy  # noqa: E402


class FieldStepTest(unittest.TestCase):
    def test_step_of_one_with_numeric_start_runs_to_high(self):
        self.assertEqual(cron_policy._field("0/1", 0, 59, "m"), list(range(60)))
        self.assertEqual(cron_policy._field("5/1", 0, 23, "h"), list(range(5, 24)))
        self.assertEqual(cron_policy._field("0/15", 0, 59, "m"), [0, 15, 30, 45])
        self.assertEqual(cron_policy._field("5", 0, 59, "m"), [5])


if __name__ == "__main__":
    unittest.main()
