"""home/tools/cron-drift: compare daily pulse run counts against cron schedules (#4689)."""
from __future__ import annotations

import contextlib
import datetime as dt
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import tomllib
import unittest

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "home" / "tools" / "cron-drift" / "run.py"

spec = importlib.util.spec_from_file_location("cron_drift", TOOL)
assert spec is not None and spec.loader is not None
cd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cd)


class CronDriftTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "brain").mkdir(parents=True)
        (self.root / "evals").mkdir(parents=True)
        self.box_dir = self.root / "state" / "box" / "tools" / "cron-drift"
        self.work_file = self.root / "state" / "home" / "work" / "cron-drift.json"

    def write_cron(self, text: str) -> None:
        (self.root / "brain" / "cron.toml").write_text(text, encoding="utf-8")

    def invoke(self, pulse_data, now_iso: str, argv: list[str] | None = None):
        out, err = io.StringIO(), io.StringIO()
        args = ["--now", now_iso] if argv is None else argv
        reader = pulse_data if callable(pulse_data) else (lambda: pulse_data)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cd.main(
                args,
                pulse_reader=reader,
                repo_root=self.root,
                box_dir=self.box_dir,
                work_file=self.work_file,
            )
        txt = out.getvalue().strip()
        return code, (json.loads(txt) if txt else None), err.getvalue()

    def test_fire_minutes_expansions_and_asia_kolkata_utc_conversion(self) -> None:
        day = dt.date(2026, 12, 29)
        self.assertEqual(cd.expected_fires_utc("*/5 * * * *", "UTC", day, "five"), 288)
        self.assertEqual(cd.expected_fires_utc("0 13 * * *", "UTC", day, "once"), 1)
        self.assertEqual(cd.expected_fires_utc("0 9-17/2 * * *", "UTC", day, "even-odd"), 5)
        # Asia/Kolkata (+05:30): 06:00 IST -> 00:30 UTC (1 fire), 0 1,4 * * * -> 19:30Z & 22:30Z (2 fires)
        self.assertEqual(cd.expected_fires_utc("0 6 * * *", "Asia/Kolkata", day, "night"), 1)
        self.assertEqual(cd.expected_fires_utc("0 1,4 * * *", "Asia/Kolkata", day, "two-ist"), 2)

    def test_over_drift_marked_new_only_on_first_report_and_unfinished_day_never_flagged(self) -> None:
        self.write_cron(
            '[jobs.tick]\nschedule = "*/15 * * * *"\ntz = "UTC"\ncommand = "bin/heartbeat"\n'
        )
        # Expected = 96/day; 4x expected = 384 runs on 2026-12-29.
        c1, r1, e1 = self.invoke(
            {"jobs": [{"job": "tick", "schedule": "*/15 * * * *", "runs": 384}]},
            "2026-12-29T12:05:00Z",
        )
        self.assertEqual(c1, 0, e1)
        # Unfinished current day (2026-12-29) is never in finished drift!
        self.assertEqual(r1["drift"], [])

        # Advance to 2026-12-30; give today 500 runs as well (still unfinished -> not flagged).
        c2, r2, e2 = self.invoke(
            {"jobs": [{"job": "tick", "schedule": "*/15 * * * *", "runs": 884}]},
            "2026-12-30T00:05:00Z",
        )
        self.assertEqual(c2, 0, e2)
        self.assertEqual(
            r2["drift"],
            [{"day": "2026-12-29", "job": "tick", "expected": 96, "actual": 384, "kind": "over", "new": True}],
        )
        written = json.loads(self.work_file.read_text(encoding="utf-8"))
        self.assertEqual(written, r2)

        # Second report on 2026-12-30 marks the same drift entry new=False.
        c3, r3, e3 = self.invoke(
            {"jobs": [{"job": "tick", "schedule": "*/15 * * * *", "runs": 888}]},
            "2026-12-30T01:05:00Z",
        )
        self.assertEqual(c3, 0, e3)
        self.assertEqual(
            r3["drift"],
            [{"day": "2026-12-29", "job": "tick", "expected": 96, "actual": 384, "kind": "over", "new": False}],
        )

    def test_under_drift_and_disabled_ran_drift(self) -> None:
        self.write_cron(
            '[jobs.hourly]\nschedule = "0 * * * *"\ntz = "UTC"\ncommand = "bin/heartbeat"\n\n'
            '[jobs.paused]\nschedule = "0 6 * * *"\ntz = "Asia/Kolkata"\ncommand = "bin/heartbeat"\nenabled = false\n'
        )
        # Expected hourly = 24; 10 runs (< 12) => under; paused has 2 runs => disabled-ran.
        self.invoke(
            {"jobs": [
                {"job": "hourly", "schedule": "0 * * * *", "runs": 10},
                {"job": "paused", "schedule": "0 6 * * *", "off": True, "runs": 2},
            ]},
            "2026-12-29T23:05:00Z",
        )
        code, rep, err = self.invoke(
            {"jobs": [
                {"job": "hourly", "schedule": "0 * * * *", "runs": 11},
                {"job": "paused", "schedule": "0 6 * * *", "off": True, "runs": 2},
            ]},
            "2026-12-30T00:05:00Z",
        )
        self.assertEqual(code, 0, err)
        by_job = {d["job"]: d for d in rep["drift"]}
        self.assertEqual(by_job["hourly"]["kind"], "under")
        self.assertEqual(by_job["hourly"]["expected"], 24)
        self.assertEqual(by_job["hourly"]["actual"], 10)
        self.assertEqual(by_job["paused"]["kind"], "disabled-ran")
        self.assertEqual(by_job["paused"]["actual"], 2)

    def test_pulse_failure_timeout_or_missing_jobs_exits_1_without_touching_last_json(self) -> None:
        self.write_cron('[jobs.a]\nschedule = "0 * * * *"\ncommand = "bin/heartbeat"\n')
        self.invoke({"jobs": [{"job": "a", "schedule": "0 * * * *", "runs": 20}]}, "2026-12-29T10:05:00Z")
        last_before = (self.box_dir / "last.json").read_text(encoding="utf-8")

        def raise_timeout():
            raise subprocess.TimeoutExpired(cmd=["teeny", "pulse"], timeout=30)

        for bad_source in (
            raise_timeout,
            lambda: (_ for _ in ()).throw(RuntimeError("pulse failed")),
            {"status": "ok", "jobs_unreadable": "store down"},
            {"status": "ok", "jobs": []},
        ):
            code, out, err = self.invoke(bad_source, "2026-12-29T11:05:00Z")
            self.assertEqual(code, 1)
            self.assertIsNone(out)
            self.assertIn("cron-drift: pulse has no per-job runs", err)
            self.assertEqual((self.box_dir / "last.json").read_text(encoding="utf-8"), last_before)

    def test_pulse_counter_reset_uses_new_value_as_delta_and_never_flags_under(self) -> None:
        self.write_cron('[jobs.hourly]\nschedule = "0 * * * *"\ncommand = "bin/heartbeat"\n')
        # Start on 12-28 with count=50 so last.json holds 50.
        self.invoke({"jobs": [{"job": "hourly", "schedule": "0 * * * *", "runs": 50}]}, "2026-12-28T23:05:00Z")
        # On 12-29 morning, count rises to 53 (delta=3), then pulse restarts and reports 4 (<53 => delta=4, total=7, reset=True).
        self.invoke({"jobs": [{"job": "hourly", "schedule": "0 * * * *", "runs": 53}]}, "2026-12-29T03:05:00Z")
        self.invoke({"jobs": [{"job": "hourly", "schedule": "0 * * * *", "runs": 4}]}, "2026-12-29T12:05:00Z")
        code, rep, _ = self.invoke({"jobs": [{"job": "hourly", "schedule": "0 * * * *", "runs": 5}]}, "2026-12-30T00:05:00Z")
        self.assertEqual(code, 0)
        day_29 = next(d for d in rep["days"] if d["day"] == "2026-12-29")
        self.assertTrue(day_29["reset"])
        self.assertEqual(day_29["jobs"][0]["actual"], 7)
        # 7 < 12 (0.5 * 24), so without reset it would be under; with reset=True it is not flagged.
        self.assertEqual([d for d in rep["drift"] if d["day"] == "2026-12-29"], [])

    def test_corrupt_last_or_days_json_quarantined_and_marked_partial(self) -> None:
        self.write_cron('[jobs.hourly]\nschedule = "0 * * * *"\ncommand = "bin/heartbeat"\n')
        self.box_dir.mkdir(parents=True, exist_ok=True)
        (self.box_dir / "last.json").write_text("{corrupt json", encoding="utf-8")
        (self.box_dir / "days.json").write_text("not-json", encoding="utf-8")

        c1, _, e1 = self.invoke({"jobs": [{"job": "hourly", "schedule": "0 * * * *", "runs": 2}]}, "2026-12-29T12:05:00Z")
        self.assertEqual(c1, 0, e1)
        self.assertTrue((self.box_dir / "last.json.bad").is_file())
        self.assertTrue((self.box_dir / "days.json.bad").is_file())

        c2, rep, _ = self.invoke({"jobs": [{"job": "hourly", "schedule": "0 * * * *", "runs": 3}]}, "2026-12-30T00:05:00Z")
        self.assertEqual(c2, 0)
        day_29 = next(d for d in rep["days"] if d["day"] == "2026-12-29")
        self.assertTrue(day_29["partial"])
        self.assertEqual([d for d in rep["drift"] if d["day"] == "2026-12-29"], [])

    def test_missed_hours_accumulate_on_next_read_and_unread_day_is_partial(self) -> None:
        self.write_cron('[jobs.hourly]\nschedule = "0 * * * *"\ncommand = "bin/heartbeat"\n')
        # Spine runs at 01:05 on 12-27 (count 1), misses 20 hours, reads at 22:05 on 12-27 (count 22 => total 22, healthy).
        self.invoke({"jobs": [{"job": "hourly", "schedule": "0 * * * *", "runs": 1}]}, "2026-12-27T01:05:00Z")
        self.invoke({"jobs": [{"job": "hourly", "schedule": "0 * * * *", "runs": 22}]}, "2026-12-27T22:05:00Z")
        # Spine is completely down all of 12-28 (never read at all!), wakes on 12-29 (count 30 => delta 8 lands in 12-29).
        self.invoke({"jobs": [{"job": "hourly", "schedule": "0 * * * *", "runs": 30}]}, "2026-12-29T04:05:00Z")
        code, rep, _ = self.invoke({"jobs": [{"job": "hourly", "schedule": "0 * * * *", "runs": 50}]}, "2026-12-30T00:05:00Z")
        self.assertEqual(code, 0)
        by_day = {d["day"]: d for d in rep["days"]}
        self.assertFalse(by_day["2026-12-27"]["partial"])
        self.assertEqual(by_day["2026-12-27"]["jobs"][0]["actual"], 22)
        self.assertTrue(by_day["2026-12-28"]["partial"])
        # Unread day 12-28 is partial and never flagged; 12-29 received the 8+0 runs (wait: 50-30=20 landed on 12-30, so 12-29 had 8 < 12 => under!).
        drift_days = {d["day"]: d["kind"] for d in rep["drift"]}
        self.assertNotIn("2026-12-28", drift_days)
        self.assertEqual(drift_days.get("2026-12-29"), "under")

    def test_overlapping_run_exits_0_without_writing_and_stale_lock_is_taken_over(self) -> None:
        self.write_cron('[jobs.a]\nschedule = "0 * * * *"\ncommand = "bin/heartbeat"\n')
        self.box_dir.mkdir(parents=True, exist_ok=True)
        now = dt.datetime(2026, 12, 30, 8, 5, tzinfo=dt.timezone.utc)
        lock = self.box_dir / "run.lock"
        # Fresh lock (5 minutes old) => overlap exits 0 without writing work_file.
        lock.write_text(json.dumps({"pid": 999999, "at": now.timestamp() - 300}), encoding="utf-8")
        code, out, _ = self.invoke({"jobs": [{"job": "a", "schedule": "0 * * * *", "runs": 5}]}, "2026-12-30T08:05:00Z")
        self.assertEqual(code, 0)
        self.assertIsNone(out)
        self.assertFalse(self.work_file.exists())

        # Stale lock (31 minutes old) => taken over and report written.
        lock.write_text(json.dumps({"pid": 999999, "at": now.timestamp() - 1860}), encoding="utf-8")
        code2, out2, _ = self.invoke({"jobs": [{"job": "a", "schedule": "0 * * * *", "runs": 5}]}, "2026-12-30T08:05:00Z")
        self.assertEqual(code2, 0)
        self.assertIsNotNone(out2)
        self.assertTrue(self.work_file.is_file())

    def test_unsupported_day_fields_and_bad_syntax_listed_and_never_flagged(self) -> None:
        self.write_cron(
            '[jobs.weekly]\nschedule = "0 9 * * 1"\ncommand = "bin/heartbeat"\n\n'
            '[jobs.monthly]\nschedule = "0 0 1 * *"\ncommand = "bin/heartbeat"\n\n'
            '[jobs.weird]\nschedule = "@hourly"\ncommand = "bin/heartbeat"\n'
        )
        self.invoke(
            {"jobs": [
                {"job": "weekly", "schedule": "0 9 * * 1", "runs": 999},
                {"job": "monthly", "schedule": "0 0 1 * *", "runs": 0},
                {"job": "weird", "schedule": "@hourly", "runs": 500},
            ]},
            "2026-12-29T12:05:00Z",
        )
        code, rep, _ = self.invoke(
            {"jobs": [
                {"job": "weekly", "schedule": "0 9 * * 1", "runs": 999},
                {"job": "monthly", "schedule": "0 0 1 * *", "runs": 0},
                {"job": "weird", "schedule": "@hourly", "runs": 500},
            ]},
            "2026-12-30T00:05:00Z",
        )
        self.assertEqual(code, 0)
        self.assertEqual(rep["unsupported"], ["monthly", "weekly", "weird"])
        self.assertEqual(rep["drift"], [])
        day_29 = next(d for d in rep["days"] if d["day"] == "2026-12-29")
        for row in day_29["jobs"]:
            self.assertIsNone(row["expected"])
            self.assertFalse(row["drift"])

    def test_unwritable_work_file_exits_1_with_path_on_stderr_without_advancing_state(self) -> None:
        self.write_cron('[jobs.a]\nschedule = "0 * * * *"\ncommand = "bin/heartbeat"\n')
        self.invoke({"jobs": [{"job": "a", "schedule": "0 * * * *", "runs": 10}]}, "2026-12-29T10:05:00Z")
        last_before = (self.box_dir / "last.json").read_text(encoding="utf-8")
        days_before = (self.box_dir / "days.json").read_text(encoding="utf-8")

        # Point work_file inside a directory replaced by a regular file so creation fails.
        blocker = self.root / "not_a_dir"
        blocker.write_text("file", encoding="utf-8")
        bad_work = blocker / "cron-drift.json"
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cd.main(
                ["--now", "2026-12-29T11:05:00Z"],
                pulse_reader=lambda: {"jobs": [{"job": "a", "schedule": "0 * * * *", "runs": 25}]},
                repo_root=self.root,
                box_dir=self.box_dir,
                work_file=bad_work,
            )
        self.assertEqual(code, 1)
        self.assertIn(str(bad_work), err.getvalue())
        self.assertEqual((self.box_dir / "last.json").read_text(encoding="utf-8"), last_before)
        self.assertEqual((self.box_dir / "days.json").read_text(encoding="utf-8"), days_before)

    def test_invalid_cron_toml_exits_2(self) -> None:
        self.write_cron("this is = [not valid toml")
        code, out, err = self.invoke({"jobs": [{"job": "a", "schedule": "0 * * * *", "runs": 1}]}, "2026-12-30T00:05:00Z")
        self.assertEqual(code, 2)
        self.assertIsNone(out)
        self.assertIn("brain/cron.toml", err)

    def test_repository_cron_toml_and_docs_mind_md_wired(self) -> None:
        jobs = tomllib.loads((REPO / "brain" / "cron.toml").read_text(encoding="utf-8"))["jobs"]
        self.assertIn("cron-drift", jobs)
        self.assertEqual(jobs["cron-drift"]["schedule"], "5 * * * *")
        self.assertEqual(jobs["cron-drift"].get("tz"), "UTC")
        self.assertEqual(jobs["cron-drift"]["command"], "bin/box cron-drift")
        mind_doc = (REPO / "docs" / "mind.md").read_text(encoding="utf-8")
        self.assertIn("cron-drift.json", mind_doc)


if __name__ == "__main__":
    unittest.main()
