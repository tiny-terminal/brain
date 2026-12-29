import tomllib
import unittest
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

if __package__:
    from .test_intake import BRAIN, cron_policy, load, x_post_jobs
    from .x.support import HOUR, T0
    from .x.test_posting import Posting
else:
    from test_intake import BRAIN, cron_policy, load, x_post_jobs
    from x.support import HOUR, T0
    from x.test_posting import Posting

from teeny_hands.x.posting_rules import DEFAULT_POST_MIN_GAP_HOURS
from teeny_hands.x import publish


class OriginalScheduleTest(unittest.TestCase):
    def check_schedule(self, source):
        jobs = tomllib.loads(source)["jobs"]
        self.assertIs(jobs["night"]["enabled"], False, "night must stay disabled")
        originals = set(x_post_jobs(jobs)) - {"gm-catchup"}
        self.assertEqual(originals, {"gm", "evening"})
        slots = {}
        for name in sorted(originals):
            job = jobs[name]
            minutes = cron_policy.fire_minutes(job["schedule"], name)
            self.assertEqual(len(minutes), 1, name)
            hour, minute = divmod(minutes[0], 60)
            local = datetime(2026, 12, 28, hour, minute, tzinfo=ZoneInfo(job["tz"]))
            utc = local.astimezone(timezone.utc)
            self.assertTrue(6 <= utc.hour < 22, f"{name} in night window")
            slots[name] = utc.hour * 60 + utc.minute
        self.assertGreaterEqual(slots["evening"] - slots["gm"],
                                (DEFAULT_POST_MIN_GAP_HOURS + 0.5) * 60, "evening gap")
        self.assertEqual(slots["evening"], 18 * 60 + 30)

    def test_originals(self):
        self.check_schedule((BRAIN / "cron.toml").read_text())

    def test_invalid_schedules(self):
        source = (BRAIN / "cron.toml").read_text()
        for name, old, new, error in [
            ("evening", 'schedule = "0 0 * * *"', 'schedule = "30 22 * * *"', "evening gap"),
            ("evening", 'schedule = "0 0 * * *"', 'schedule = "30 4 * * *"', "night window"),
            ("night", "enabled = false", "enabled = true", "night must stay disabled"),
        ]:
            with self.subTest(error=error):
                start = source.index(f"[jobs.{name}]")
                fixture = source[:start] + source[start:].replace(old, new, 1)
                with self.assertRaisesRegex(AssertionError, error):
                    self.check_schedule(fixture)

    def test_invalid_toml(self):
        with self.assertRaises(tomllib.TOMLDecodeError):
            self.check_schedule("[jobs")

    def test_evening_skips_repeated_material(self):
        prompt = load("evening")["prompt"]
        self.assertIn("skip when the draft says what any of my recent posts", prompt)
        self.assertIn('{"action": "skip", "reason": "..."}', prompt)


class EveningSlotTest(Posting):
    def check_gap(self, gm_hour):
        self.at(T0 + (gm_hour - 7) * HOUR)
        publish.post({"text": "gm"})
        self.at(T0 + 11.5 * HOUR)
        self.assertIn("too soon", publish.slot()["why"])
        self.assertEqual(len(self.posted()), 1)

    def test_late_gm_shuts_evening(self):
        self.check_gap(14)

    def test_catchup_shuts_evening(self):
        self.check_gap(17)

    def test_spent_cap_shuts_evening(self):
        self.configure(X_POSTS_MAX_PER_DAY="1")
        self.at(T0 + 6 * HOUR)
        publish.post({"text": "gm"})
        self.at(T0 + 11.5 * HOUR)
        self.assertIn("the cap is 1", publish.slot()["why"])
        self.assertEqual(len(self.posted()), 1)
