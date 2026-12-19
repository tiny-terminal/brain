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


class ScheduleTimeZone(unittest.TestCase):
    """A tz that is not a time zone name used to pass the policy check and
    be seeded for the core to refuse at boot."""

    def load(self, text, default_tz=""):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cron.toml"
            path.write_text(text)
            return cron_policy.load(path, None, default_tz)

    def test_a_tz_that_names_no_zone_is_refused(self):
        job = '[jobs.wake]\nschedule = "0 6 * * *"\ncommand = "bin/heartbeat"\n'
        for text in (job + 'tz = "Mars/Olympus"\n', job + "tz = 123\n",
                     job + 'tz = "Asia/Kolkata "\n', 'tz = "Mars/Olympus"\n' + job):
            with self.subTest(text=text), self.assertRaises(cron_policy.PolicyError):
                self.load(text)
        with self.assertRaises(cron_policy.PolicyError):
            self.load(job, default_tz="Mars/Olympus")

    def test_a_real_tz_still_loads(self):
        job = '[jobs.wake]\nschedule = "0 6 * * *"\ncommand = "bin/heartbeat"\n'
        self.assertEqual(self.load(job + 'tz = "Asia/Kolkata"\n')[0]["tz"], "Asia/Kolkata")
        self.assertEqual(self.load('tz = "UTC"\n' + job)[0]["tz"], "UTC")
        self.assertEqual(self.load(job)[0]["tz"], "UTC")


if __name__ == "__main__":
    unittest.main()
