"""bin/lib/cron_policy.py's cron field reader: a field written with more
digits than Python will convert (a wake's cron expression, a candidate's
schedule) is read by its value or refused as a PolicyError, never a raw
ValueError past the callers that only catch PolicyError."""

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import cron_policy  # noqa: E402


class CronFieldWithTooManyDigits(unittest.TestCase):
    def test_a_field_of_nothing_but_zeros_is_zero(self):
        self.assertEqual(cron_policy.fire_minutes("0" * 5000 + " 3 * * *", "cron"), [180])

    def test_a_field_padded_with_zeros_reads_its_value(self):
        self.assertEqual(cron_policy.fire_minutes("0" * 4999 + "5 3 * * *", "cron"), [185])

    def test_a_step_too_big_to_convert_still_steps_once(self):
        self.assertEqual(cron_policy.fire_minutes("*/" + "9" * 5000 + " 3 * * *", "cron"), [180])

    def test_a_value_too_big_to_convert_is_a_policy_error(self):
        with self.assertRaises(cron_policy.PolicyError):
            cron_policy.fire_minutes("9" * 5000 + " 3 * * *", "cron")
        with self.assertRaises(cron_policy.PolicyError):
            cron_policy.fire_minutes("0-" + "9" * 5000 + " 3 * * *", "cron")

    def test_a_step_of_one_still_runs_to_the_end_of_the_field(self):
        # Cron reads `5/1` as 5..59 (a step from five), not as minute five
        # alone; reading it as one minute let `0/1 * * * *` pass the
        # five-minute gap rule as an hourly job.
        self.assertEqual(cron_policy.fire_minutes("5/1 3 * * *", "cron"), list(range(185, 240)))
        every = cron_policy.fire_minutes("0/1 * * * *", "cron")
        self.assertEqual((len(every), cron_policy.min_gap(every)), (1440, 1))

    def test_a_plain_field_still_reads(self):
        self.assertEqual(cron_policy.fire_minutes("5 3 * * *", "cron"), [185])


if __name__ == "__main__":
    unittest.main()
