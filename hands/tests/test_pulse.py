"""The pulse shows how the mind's own wakes ended (`mind`), while `jobs`
still leaves them out."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import cron_store  # noqa: E402
import pulse  # noqa: E402

T0 = 1_795_996_800.0  # 2026-11-30T00:00:00Z
H = 3_600_000  # an hour in ms
NOW_MS = int(T0 * 1000)

JOBS = [
    {"id": "1", "name": "teeny.mind", "job_type": "agent", "expression": "0 */2 * * *", "enabled": True},
    {"id": "2", "name": "mind.inbox", "job_type": "agent", "expression": "30 * * * *", "enabled": True},
    {"id": "3", "name": "teeny.post", "job_type": "shell", "expression": "0 9 * * *", "enabled": True},
]


def run(job_id, hours_ago, status="ok", output=None, seq=None):
    finished = NOW_MS - int(hours_ago * H)
    return {"job_id": job_id, "status": status, "started_ms": finished - 1000, "finished_ms": finished,
            "seq": seq if seq is not None else finished, "duration_ms": 1000, "output": output}


class MindPulse(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {"TEENY_ROOT": str(self.tmp.name), "TEENY_NOW": str(T0)})
        env.start()
        self.addCleanup(env.stop)
        self.runs = []
        self.down = False

        def jobs(*_a, **_k):
            if self.down:
                raise cron_store.Unavailable("down")
            return [dict(j) for j in JOBS]

        def runs(*_a, **_k):
            if self.down:
                raise cron_store.Unavailable("down")
            return [dict(r) for r in self.runs]

        for name, fake in (("jobs", jobs), ("runs", runs)):
            patch = mock.patch.object(cron_store, name, side_effect=fake)
            patch.start()
            self.addCleanup(patch.stop)

    def test_errors_and_interrupted_wakes_of_the_mind_are_counted(self):
        self.runs = [run("1", 40, "error", "boom"), run("1", 30, "error", "bang"),
                     run("1", 20, "skipped"), run("1", 10, "skipped"), run("1", 5, "cancelled"),
                     run("1", 3), run("1", 1)]
        got = pulse.pulse(2)["mind"]
        self.assertEqual(got, {"window_hours": 48, "runs": 7, "errors": 2, "interrupted": 3, "streak": 0,
                               "last_error": {"at": "2026-11-29T19:00:00Z", "job": "teeny.mind",
                                              "status": "cancelled", "first_line": ""}})

    def test_mind_dot_wakes_count_too_and_other_jobs_do_not(self):
        self.runs = [run("2", 2, "error", "inbox broke"), run("3", 1, "error", "post broke"), run("2", 30, "error")]
        got = pulse.pulse(1)["mind"]
        self.assertEqual((got["runs"], got["errors"], got["interrupted"]), (1, 1, 0))
        self.assertEqual(got["last_error"], {"at": "2026-11-29T22:00:00Z", "job": "mind.inbox",
                                             "status": "error", "first_line": "inbox broke"})

    def test_the_mind_stays_out_of_jobs(self):
        self.runs = [run("1", 2, "error", "boom"), run("2", 1, "error", "boom"), run("3", 1)]
        self.assertEqual([j["job"] for j in pulse.pulse(1)["jobs"]], ["post"])

    def test_the_streak_counts_non_ok_runs_ending_at_the_newest(self):
        self.runs = [run("1", 5, "error"), run("1", 4), run("2", 3, "error"), run("1", 2, "skipped"),
                     run("1", 1, "error", "last")]
        got = pulse.pulse(1)["mind"]
        self.assertEqual(got["streak"], 3)
        self.assertEqual(got["last_error"]["first_line"], "last")
        self.runs.append(run("2", 0.5))
        self.assertEqual(pulse.pulse(1)["mind"]["streak"], 0)

    def test_the_other_keys_are_unchanged(self):
        self.runs = [run("3", 2, "error", "x"), run("3", 1), run("1", 1, "error", "boom")]
        got = pulse.pulse(1)
        self.assertEqual(set(got), {"at", "since", "days", "outcomes", "jobs", "audience", "audience_unread", "mind"})
        self.assertEqual(got["jobs"], [{"job": "post", "kind": "script", "schedule": "0 9 * * *",
                                        "owner": "pinned (the operator's)", "last": "ok",
                                        "last_at": "2026-11-29T23:00:00Z", "runs": 2, "failed": 1,
                                        "last_failures": [{"at": "2026-11-29T22:00:00Z"}]}])
        self.assertEqual([e["job"] for e in got["outcomes"].get("failing", [])], ["teeny.post"])

    def test_no_mind_runs_in_the_window(self):
        self.runs = [run("1", 30, "error", "old"), run("3", 1)]
        self.assertEqual(pulse.pulse(1)["mind"], {"window_hours": 24, "runs": 0, "errors": 0, "interrupted": 0,
                                                  "streak": 0, "last_error": None})

    def test_an_error_text_that_is_null_or_only_an_exit_code(self):
        self.runs = [run("1", 2, "error", None)]
        self.assertEqual(pulse.pulse(1)["mind"]["last_error"]["first_line"], "")
        self.runs = [run("1", 2, "error", "exit 137")]
        self.assertEqual(pulse.pulse(1)["mind"]["last_error"]["first_line"], "exit 137")
        self.runs = [run("1", 2, "error", 1)]
        self.assertEqual(pulse.pulse(1)["mind"]["last_error"]["first_line"], "1")

    def test_a_deleted_one_off_wake_still_counts_and_stays_out_of_jobs(self):
        # a one-off `mind.once` that succeeded and was deleted after its run, and a deleted script job
        JOBS.extend([{"id": "4", "name": "mind.once", "job_type": "agent", "expression": None, "enabled": True,
                      "deleted": True},
                     {"id": "5", "name": "teeny.gone", "job_type": "shell", "expression": None, "enabled": True,
                      "deleted": True}])
        self.addCleanup(JOBS.__delitem__, slice(3, None))
        self.runs = [run("1", 3, "error", "boom"), run("4", 2, "ok", "done"), run("5", 1, "error", "x")]
        got = pulse.pulse(1)
        self.assertEqual((got["mind"]["runs"], got["mind"]["streak"]), (2, 0))
        self.assertEqual([j["job"] for j in got["jobs"]], ["post"])
        self.runs = [run("1", 3), run("4", 2, "error", "once broke")]
        got = pulse.pulse(1)["mind"]
        self.assertEqual((got["runs"], got["errors"], got["streak"]), (2, 1, 1))
        self.assertEqual(got["last_error"]["job"], "mind.once")

    def test_the_store_is_read_once_with_the_deleted_jobs(self):
        pulse.pulse(1)
        cron_store.jobs.assert_called_once_with(include_deleted=True)
        cron_store.runs.assert_called_once_with()

    def test_an_unreadable_store(self):
        self.down = True
        got = pulse.pulse(1)
        self.assertEqual(got["mind"], {"error": "unreadable"})
        self.assertEqual(got["jobs_unreadable"], "the core's cron store could not be read")
        self.assertNotIn("jobs", got)

    def test_a_long_multi_line_error_keeps_its_first_line_cut_to_200(self):
        self.runs = [run("1", 2, "error", "\n" + "a" * 300 + "\nsecond line\nthird")]
        self.assertEqual(pulse.pulse(1)["mind"]["last_error"]["first_line"], "a" * 200)

    def test_an_output_with_a_summary_and_an_error_gives_its_first_line(self):
        # the core joins a run's summary then its error into one output (core/src/cron/map.ts, runView)
        self.runs = [run("1", 2, "error", "s0\nboom")]
        self.assertEqual(pulse.pulse(1)["mind"]["last_error"]["first_line"], "s0")

    def test_a_wake_that_finished_after_at_is_not_counted(self):
        self.runs = [run("1", 2), run("1", -0.01, "error", "late")]
        got = pulse.pulse(1)["mind"]
        self.assertEqual((got["runs"], got["errors"], got["streak"], got["last_error"]), (1, 0, 0, None))


if __name__ == "__main__":
    unittest.main()
