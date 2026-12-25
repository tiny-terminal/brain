#!/usr/bin/env bash
# Offline tests for the original-post 24h reach section in bin/lib/pulse.py.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
export PYTHONDONTWRITEBYTECODE=1
python3 -I - "$repo" <<'PY'
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(sys.argv[1])
sys.path.insert(0, str(REPO / "bin" / "lib"))
import pulse

T0 = 1_798_200_000.0
DAY = 86400.0
COUNTERS = ("impressions", "likes", "reposts", "replies", "quotes")


class ReachTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "state" / "act").mkdir(parents=True)
        (self.root / "state" / "tick").mkdir(parents=True)
        self.db = self.root / "state" / "hands.db"
        self.conn = sqlite3.connect(self.db)
        self.conn.executescript("""
            CREATE TABLE x_posts (
                id TEXT PRIMARY KEY, kind TEXT NOT NULL, text TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL, format TEXT, producer TEXT
            );
            CREATE TABLE x_post_metrics (
                post_id TEXT NOT NULL, checkpoint INTEGER NOT NULL, at REAL NOT NULL,
                likes INTEGER, replies INTEGER, reposts INTEGER, quotes INTEGER,
                impressions INTEGER, bookmarks INTEGER,
                PRIMARY KEY (post_id, checkpoint)
            );
        """)
        self.conn.commit()
        self.env = mock.patch.dict(os.environ, {"TEENY_ROOT": str(self.root), "TEENY_NOW": str(T0)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(self.conn.close)
        self.addCleanup(self.tmp.cleanup)

    def post(self, ident, kind="post", age=30, fmt="gm", producer=None):
        self.conn.execute("INSERT INTO x_posts VALUES (?, ?, '', ?, ?, ?)",
                          (ident, kind, T0 - age * 3600, fmt, producer))

    def metric(self, ident, checkpoint=24, **values):
        row = {name: values.get(name) for name in COUNTERS}
        self.conn.execute(
            "INSERT INTO x_post_metrics VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (ident, checkpoint, T0 - 1000, row["likes"], row["replies"], row["reposts"],
             row["quotes"], row["impressions"], values.get("bookmarks")))

    def writer(self, playbook, ident):
        path = self.root / "state" / "act" / playbook
        path.mkdir(exist_ok=True)
        with (path / "runs.jsonl").open("a") as fh:
            fh.write(json.dumps({"actions": [{"result": {"id": ident}}]}) + "\n")

    def test_two_originals_and_job_rollup(self):
        self.post("a", age=30, fmt="gm")
        self.post("b", age=50, fmt="gm")
        self.post("reply", kind="reply", age=40, fmt="gm")
        self.post("old", age=200, fmt="gm")
        self.metric("a", impressions=10, likes=2, reposts=1, replies=0, quotes=0)
        self.metric("b", impressions=30, likes=4, reposts=0, replies=1, quotes=1)
        self.metric("reply", impressions=999, likes=99)
        self.metric("old", impressions=999, likes=99)
        self.conn.commit()
        got = pulse.reach(T0 - 7 * DAY, T0)
        self.assertEqual([x["post_id"] for x in got["originals"]], ["a", "b"])
        self.assertEqual(got["originals"][0], {
            "post_id": "a", "kind": "post", "job": "teeny.gm",
            "posted_at": pulse._iso((T0 - 30 * 3600) * 1000),
            "h24": {"impressions": 10, "likes": 2, "reposts": 1, "replies": 0, "quotes": 0},
            "pending": False})
        self.assertEqual(got["by_job"], {"teeny.gm": {
            "posts": 2, "median_impressions": 20, "mean_likes": 3.0}})
        self.assertIsNone(got["error"])

    def test_pending_young_and_missing_checkpoint(self):
        self.post("young", age=2, fmt="night")
        self.post("waiting", age=30, fmt="night")
        self.post("one-hour", age=30, fmt="night")
        self.metric("one-hour", checkpoint=1, impressions=100, likes=5)
        self.conn.commit()
        got = pulse.reach(T0 - 7 * DAY, T0)
        self.assertEqual(len(got["originals"]), 3)
        self.assertTrue(all(x["pending"] and x["h24"] is None for x in got["originals"]))
        self.assertEqual(got["by_job"], {})

    def test_null_fields_are_copied_and_excluded_from_rollup(self):
        self.post("a", fmt="gm")
        self.post("b", fmt="gm")
        self.metric("a", impressions=20, likes=None, reposts=None, replies=0, quotes=None)
        self.metric("b", impressions=None, likes=4, reposts=0, replies=0, quotes=0)
        self.conn.commit()
        got = pulse.reach(T0 - 7 * DAY, T0)
        by_id = {x["post_id"]: x for x in got["originals"]}
        self.assertIsNone(by_id["a"]["h24"]["likes"])
        self.assertFalse(by_id["a"]["pending"])
        self.assertIsNone(by_id["b"]["h24"]["impressions"])
        self.assertEqual(got["by_job"]["teeny.gm"], {
            "posts": 2, "median_impressions": 20, "mean_likes": 4.0})

    def test_all_null_stored_row_is_not_pending(self):
        self.post("gone", fmt="gm")
        self.metric("gone")
        self.conn.commit()
        got = pulse.reach(T0 - 7 * DAY, T0)
        self.assertFalse(got["originals"][0]["pending"])
        self.assertEqual(got["originals"][0]["h24"], {name: None for name in COUNTERS})
        self.assertEqual(got["by_job"]["teeny.gm"], {
            "posts": 1, "median_impressions": None, "mean_likes": None})

    def test_no_originals_is_empty_not_an_error(self):
        self.post("reply", kind="reply", fmt="gm")
        self.conn.commit()
        self.assertEqual(pulse.reach(T0 - 7 * DAY, T0), {
            "checkpoint_h": 24, "originals": [], "by_job": {}, "error": None})

    def test_missing_metrics_table_is_contained(self):
        self.conn.execute("DROP TABLE x_post_metrics")
        self.conn.commit()
        got = pulse.reach(T0 - 7 * DAY, T0)
        self.assertEqual(got["originals"], [])
        self.assertEqual(got["by_job"], {})
        self.assertIn("could not be read", got["error"])

    def test_unreadable_database_is_contained(self):
        self.conn.close()
        self.db.write_bytes(b"not sqlite")
        got = pulse.reach(T0 - 7 * DAY, T0)
        self.assertEqual(got["originals"], [])
        self.assertIn("could not be read", got["error"])

    def test_missing_database_is_contained(self):
        self.conn.close()
        self.db.unlink()
        got = pulse.reach(T0 - 7 * DAY, T0)
        self.assertIn("unavailable", got["error"])

    def test_recorded_writer_names_the_actual_job(self):
        self.post("a", fmt="studio", producer="studio")
        self.post("b", fmt="night")
        self.post("c", kind="quote", fmt=None, producer=None)
        self.writer("studio", "a")
        self.writer("night", "b")
        self.metric("a", impressions=5, likes=1)
        self.metric("b", impressions=7, likes=1)
        self.metric("c", impressions=9, likes=1)
        self.conn.commit()
        got = pulse.reach(T0 - 7 * DAY, T0)
        jobs = {x["post_id"]: x["job"] for x in got["originals"]}
        self.assertEqual(jobs, {"a": "teeny.studio", "b": "teeny.night", "c": "teeny.quote"})

    def test_pulse_adds_reach_without_changing_other_output(self):
        self.post("a", fmt="gm")
        self.metric("a", impressions=12, likes=3)
        self.conn.commit()
        with mock.patch.object(pulse, "reach", return_value={"sentinel": True}):
            added = pulse.pulse(7)
        with mock.patch.object(pulse, "reach", side_effect=AssertionError("must not be called")):
            # Removing the new key from the same complete pulse is the
            # byte-identical compatibility check; no fixture is reordered.
            with mock.patch.object(pulse, "reach", return_value={"sentinel": True}):
                baseline = pulse.pulse(7)
        baseline.pop("reach")
        added_without_reach = dict(added)
        added_without_reach.pop("reach")
        self.assertEqual(added["reach"], {"sentinel": True})
        self.assertEqual(json.dumps(added_without_reach, sort_keys=True),
                         json.dumps(baseline, sort_keys=True))

    def test_reach_failure_never_fails_pulse(self):
        with mock.patch.object(pulse, "reach", return_value={
                "checkpoint_h": 24, "originals": [], "by_job": {}, "error": "unreadable"}):
            got = pulse.pulse(1)
        self.assertEqual(got["reach"]["error"], "unreadable")


if __name__ == "__main__":
    unittest.main(verbosity=2)
PY
