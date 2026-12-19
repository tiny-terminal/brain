"""bin/lib/cron_policy.py's cron field reader: a field written with more
digits than Python will convert (a wake's cron expression, a candidate's
schedule) is read by its value or refused as a PolicyError, never a raw
ValueError past the callers that only catch PolicyError."""

import sys
import tempfile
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

    def test_a_plain_field_still_reads(self):
        self.assertEqual(cron_policy.fire_minutes("5 3 * * *", "cron"), [185])


class ScheduleDayFields(unittest.TestCase):
    """fire_minutes reads minute/hour only, so a numeric day field naming
    no day used to pass the policy check and be seeded as-is."""

    def load(self, schedule):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cron.toml"
            path.write_text(f'[jobs.wake]\nschedule = "{schedule}"\ncommand = "bin/heartbeat"\n')
            return cron_policy.load(path, None)

    def test_a_day_field_naming_no_day_is_refused(self):
        for schedule in ("0 6 32 * *", "0 6 0 * *", "0 6 * 13 *", "0 6 * 0 *",
                         "0 6 * * 8", "0 6 */0 * *", "0 6 5-2 * *", "0 6 * * 1,9"):
            with self.subTest(schedule=schedule):
                with self.assertRaises(cron_policy.PolicyError):
                    self.load(schedule)

    def test_a_day_that_never_occurs_is_refused(self):
        # In range field by field, yet no such date: February's 30th/31st
        # and a 30-day month's 31st, with no weekday to fire instead.
        for schedule in ("0 6 31 2 *", "0 6 30 2 *", "0 6 31 4 *", "0 6 31 2,4,6,9,11 *"):
            with self.subTest(schedule=schedule):
                with self.assertRaises(cron_policy.PolicyError):
                    self.load(schedule)

    def test_a_real_day_field_still_loads(self):
        for schedule in ("0 6 29 2 0", "0 6 * * 7", "0 6 */2 1-6 1-5", "0 6 * * MON",
                         "0 6 29 2 *", "0 6 31 1,2 *", "0 6 31 2 1", "0 6 * * 1#2", "0 6 * * 5L"):
            with self.subTest(schedule=schedule):
                self.assertEqual(len(self.load(schedule)), 1)


if __name__ == "__main__":
    unittest.main()
