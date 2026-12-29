#!/usr/bin/env bash
# Offline tests for the pulse's per-day mind wake counts.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
export PYTHONPATH="$repo/bin/lib:$repo/hands/lib"
python3 -I - "$repo" <<'PY'
import datetime as dt
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

repo = Path(sys.argv[1])
sys.path.insert(0, str(repo / "bin" / "lib"))
import cron_store
import pulse

UTC = dt.timezone.utc
T0 = dt.datetime(2026, 12, 29, tzinfo=UTC).timestamp()


def ms(text):
    return int(dt.datetime.fromisoformat(text).replace(tzinfo=UTC).timestamp() * 1000)


def run(job_id, at, status="ok", finished=True):
    row = {"job_id": job_id, "status": status, "started_ms": ms(at)}
    if finished:
        row["finished_ms"] = ms(at) + 1000
    return row


def job(job_id, name):
    return {"id": job_id, "name": name, "job_type": "agent", "expression": "* * * * *", "enabled": True}


class MindPulseTest(unittest.TestCase):
    def setUp(self):
        self.jobs = [job("main", "teeny.mind"), job("worker", "mind.worker"),
                     job("wake", "teeny.mind.extra"), job("reminder", "teeny.reminder")]
        self.runs = []
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(pulse.hand, "now", return_value=T0).start()
        mock.patch.object(pulse.evolve_evidence, "outcomes", return_value={}).start()
        mock.patch.object(pulse, "audience", return_value=[]).start()
        mock.patch.object(pulse, "_act_failures", return_value={}).start()
        mock.patch.object(pulse, "_tick_failures", return_value={"failed": 0, "last_error": None, "last_failures": []}).start()
        mock.patch.object(pulse, "inbox_passes", return_value=None).start()
        mock.patch.object(pulse.notes_keep, "alerts", return_value=[]).start()
        mock.patch.object(pulse, "_names", return_value=set()).start()

    def fake_store(self):
        mock.patch.object(cron_store, "jobs", return_value=self.jobs).start()
        mock.patch.object(cron_store, "runs", return_value=self.runs).start()

    def test_counts_days_and_only_quiet_days_have_fewer_than_three_ok(self):
        self.runs = [run("main", f"2026-12-28T{h:02d}:00:00") for h in range(23)]
        self.runs += [run("main", f"2026-12-28T{h:02d}:30:00") for h in range(23)]
        self.runs += [run("worker", "2026-12-27T03:30:00")]
        self.fake_store()
        out = pulse.pulse(2)["mind"]
        self.assertEqual(out["days"], [
            {"date": "2026-12-27", "runs": 1, "ok": 1, "error": 0, "other": 0},
            {"date": "2026-12-28", "runs": 46, "ok": 46, "error": 0, "other": 0},
            {"date": "2026-12-29", "runs": 0, "ok": 0, "error": 0, "other": 0},
        ])
        self.assertEqual(out["quiet_days"], ["2026-12-27", "2026-12-29"])
        self.assertEqual(out["jobs"], ["mind.worker", "teeny.mind"])
        self.assertEqual(out["skipped_runs"], 0)

    def test_pulse_keeps_existing_keys_and_jobs_still_excludes_mind(self):
        self.runs = [run("main", "2026-12-29T01:00:00"), run("reminder", "2026-12-29T02:00:00")]
        self.fake_store()
        out = pulse.pulse()
        self.assertEqual(set(out), {"at", "since", "days", "outcomes", "jobs", "mind", "audience", "audience_unread"})
        self.assertEqual([row["job"] for row in out["jobs"]], ["reminder"])
        self.assertEqual(out["mind"]["days"][-1]["runs"], 1)

    def test_store_failure_is_contained(self):
        error = cron_store.Unavailable("core unavailable")
        mock.patch.object(cron_store, "jobs", side_effect=error).start()
        out = pulse.pulse()
        self.assertEqual(out["mind"], {"error": "core unavailable"})
        self.assertIn("jobs_unreadable", out)
        self.assertNotIn("jobs", out)

    def test_unfinished_runs_are_skipped_and_counted(self):
        self.runs = [run("main", "2026-12-29T01:00:00", finished=False),
                     run("main", "2026-12-29T01:00:00", finished=True)]
        self.runs[1]["finished_ms"] = True
        self.fake_store()
        out = pulse.pulse()["mind"]
        self.assertEqual(out["skipped_runs"], 2)
        self.assertEqual(out["days"][0]["runs"], 0)
        self.assertEqual(out["jobs"], [])

    def test_job_id_that_merely_contains_mind_is_not_counted(self):
        self.runs = [run("reminder", "2026-12-29T01:00:00")]
        self.fake_store()
        out = pulse.pulse()["mind"]
        self.assertEqual(out["days"][0]["runs"], 0)
        self.assertEqual(out["jobs"], [])

    def test_no_mind_runs_lists_zero_days_and_empty_jobs(self):
        self.fake_store()
        out = pulse.pulse(2)["mind"]
        self.assertEqual([day["runs"] for day in out["days"]], [0, 0, 0])
        self.assertEqual(out["quiet_days"], ["2026-12-27", "2026-12-28", "2026-12-29"])
        self.assertEqual(out["jobs"], [])

    def test_statuses_and_window_edges(self):
        self.runs = [run("main", "2026-12-29T01:00:00", "error"),
                     run("main", "2026-12-29T02:00:00", "running"),
                     run("main", "2026-12-20T00:00:00")]
        self.fake_store()
        out = pulse.pulse()["mind"]
        self.assertEqual(out["days"][-1], {"date": "2026-12-29", "runs": 2, "ok": 0, "error": 1, "other": 1})


if __name__ == "__main__":
    unittest.main(verbosity=2)
PY
