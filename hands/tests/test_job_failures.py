"""Tests for home/tools/job-failures/run.py (issue #4306)."""

from __future__ import annotations

import fcntl
import importlib.util
import json
import os
import stat
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
import evolve_evidence  # noqa: E402

TOOL_PATH = REPO / "home" / "tools" / "job-failures" / "run.py"
spec = importlib.util.spec_from_file_location("job_failures_run", TOOL_PATH)
assert spec is not None and spec.loader is not None
job_failures = importlib.util.module_from_spec(spec)
spec.loader.exec_module(job_failures)


class JobFailuresTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "state" / "home"
        self.work = self.home / "work"
        self.box = self.root / "state" / "box" / "tools" / "job-failures"
        self.bin_dir = self.home / "bin"
        self.bin_dir.mkdir(parents=True)
        self.work.mkdir(parents=True)
        self.box.mkdir(parents=True)
        self.cli = self.bin_dir / "teeny"
        self.brain_cron = self.root / "cron.toml"
        self.pinned_cron = self.root / "cron.pinned.toml"
        self.brain_cron.write_text('[jobs.originals-count]\nschedule = "30 9 * * *"\ncommand = "bin/box originals-count"\n', encoding="utf-8")
        self.pinned_cron.write_text('[jobs.x402-fund]\nschedule = "0 * * * *"\ncommand = "hands/x402 fund"\n', encoding="utf-8")

        self._env = dict(os.environ)
        os.environ["TEENY_CLI"] = str(self.cli)
        os.environ["JOB_FAILURES_BOX_DIR"] = str(self.box)
        os.environ["JOB_FAILURES_WORK_DIR"] = str(self.work)
        os.environ["JOB_FAILURES_BRAIN_CRON"] = str(self.brain_cron)
        os.environ["JOB_FAILURES_PINNED_CRON"] = str(self.pinned_cron)
        os.environ["JOB_FAILURES_NOW"] = "2026-12-29T18:17:00Z"

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        self.tmp.cleanup()

    def install_pulse(self, body: str) -> None:
        self.cli.write_text("#!/usr/bin/env python3\nimport json, sys, time\n" + body, encoding="utf-8")
        self.cli.chmod(self.cli.stat().st_mode | stat.S_IEXEC)

    def test_cron_entry_and_mind_prompt_sentence_including_open_issue_dedup_rule(self) -> None:
        cron = tomllib.loads((REPO / "brain" / "cron.toml").read_text(encoding="utf-8"))
        job = cron["jobs"]["job-failures"]
        self.assertEqual(job["schedule"], "17 * * * *")
        self.assertEqual(job["command"], "bin/box job-failures")

        mind_md = (REPO / "brain" / "agents" / "mind.md").read_text(encoding="utf-8")
        sentence = (
            "When work/job-failures.json lists a job with status new and no open issue already "
            "names that job id, open one issue titled with the job id, giving its failed and "
            "total runs and its newest failure time, with the evolve:frozen label when its kind "
            "is pinned; never open a second issue for the same job and first_seen_at."
        )
        self.assertIn(sentence, mind_md)

    def test_filters_half_failure_rate_separates_ghosts_and_tracks_new_ongoing_recovered(self) -> None:
        pulse = {
            "status": "ok",
            "at": "2026-12-29T18:00:00Z",
            "since": "2026-12-27T18:00:00Z",
            "days": 2,
            "jobs": [
                {"job": "x402-fund", "runs": 12, "failed": 10, "last_failures": [{"at": "2026-12-29T17:00:00Z"}]},
                {"job": "originals-count", "runs": 6, "failed": 4, "last_failures": [{"at": "2026-12-29T09:30:00Z"}]},
                {"job": "healthy-job", "runs": 20, "failed": 1},
                {"job": "removed-ghost", "runs": 3, "failed": 2},
            ],
        }
        self.install_pulse(f"print(json.dumps({pulse!r}))\n")
        self.assertEqual(job_failures.main([]), 0)
        rep1 = json.loads((self.work / "job-failures.json").read_text(encoding="utf-8"))
        self.assertEqual(rep1["window_hours"], 48)
        self.assertEqual([j["job"] for j in rep1["jobs"]], ["x402-fund", "originals-count"])
        by_id = {j["job"]: j for j in rep1["jobs"]}
        self.assertEqual((by_id["x402-fund"]["kind"], by_id["x402-fund"]["status"]), ("pinned", "new"))
        self.assertEqual((by_id["originals-count"]["kind"], by_id["originals-count"]["status"]), ("mine", "new"))
        self.assertEqual(rep1["ghosts"], [{"job": "removed-ghost", "failed": 2}])
        self.assertEqual(rep1["recovered"], [])

        # Second run marks ongoing with the same first_seen_at
        os.environ["JOB_FAILURES_NOW"] = "2026-12-29T19:17:00Z"
        self.assertEqual(job_failures.main([]), 0)
        rep2 = json.loads((self.work / "job-failures.json").read_text(encoding="utf-8"))
        for row in rep2["jobs"]:
            self.assertEqual(row["status"], "ongoing")
            self.assertEqual(row["first_seen_at"], "2026-12-29T18:17:00Z")

        # Recovery drops job from state and lists it once in recovered
        pulse["jobs"] = [pulse["jobs"][0]]
        self.install_pulse(f"print(json.dumps({pulse!r}))\n")
        os.environ["JOB_FAILURES_NOW"] = "2026-12-29T20:17:00Z"
        self.assertEqual(job_failures.main([]), 0)
        rep3 = json.loads((self.work / "job-failures.json").read_text(encoding="utf-8"))
        self.assertEqual([j["job"] for j in rep3["jobs"]], ["x402-fund"])
        self.assertEqual(rep3["recovered"], [{"job": "originals-count", "first_seen_at": "2026-12-29T18:17:00Z"}])
        saved = json.loads((self.box / "state.json").read_text(encoding="utf-8"))
        self.assertNotIn("originals-count", saved["jobs"])

    def test_parity_with_evolve_evidence_failing_classification(self) -> None:
        ev = evolve_evidence.failing(
            {"teeny.x402-fund": 5, "teeny.originals-count": 3, "teeny.old-removed": 2},
            {},
            self.brain_cron,
            self.pinned_cron,
        )
        ev_map = {}
        for item in ev:
            where = item["where"]
            ev_map[item["job"].removeprefix("teeny.")] = (
                "pinned" if where.startswith("frozen:") else "mine" if where.startswith("yours:") else "ghost"
            )
        mine, pinned, ok = job_failures.load_cron_sets(self.brain_cron, self.pinned_cron)
        self.assertTrue(ok)
        for job_name, expected in ev_map.items():
            self.assertEqual(job_failures.classify_job(job_name, mine, pinned, ok), expected)

    def test_error_cases_timeout_unparseable_missing_fields_corrupt_state_unparseable_cron_write_error_and_lock(self) -> None:
        # 1. Pulse timeout / failure leaves files untouched and exits 1
        os.environ["JOB_FAILURES_TIMEOUT"] = "0.1"
        self.install_pulse("time.sleep(1.0)\n")
        self.assertEqual(job_failures.main([]), 1)
        self.assertFalse((self.work / "job-failures.json").exists())
        os.environ["JOB_FAILURES_TIMEOUT"] = "5"

        # 2. Unparseable pulse exits 2
        self.install_pulse("print('not-json')\n")
        self.assertEqual(job_failures.main([]), 2)
        self.assertFalse((self.work / "job-failures.json").exists())

        # 3. Missing runs/failed goes to skipped; corrupt state.json rebuilds; unparseable cron sets kind=None & ghosts=[]
        (self.box / "state.json").write_text("{corrupt", encoding="utf-8")
        self.brain_cron.write_text("not valid toml [[[", encoding="utf-8")
        pulse = {
            "status": "ok",
            "days": 2,
            "jobs": [
                {"job": "bad-row", "runs": 4},
                {"job": "mystery-job", "runs": 4, "failed": 3},
            ],
        }
        self.install_pulse(f"print(json.dumps({pulse!r}))\n")
        self.assertEqual(job_failures.main([]), 0)
        rep = json.loads((self.work / "job-failures.json").read_text(encoding="utf-8"))
        self.assertEqual(rep["skipped"], ["bad-row"])
        self.assertEqual(rep["ghosts"], [])
        self.assertIsNone(rep["jobs"][0]["kind"])
        self.assertEqual(rep["jobs"][0]["status"], "new")

        # 4. Overlapping lock exits 0 without changing files
        lock_fh = open(self.box / "lock", "a+", encoding="utf-8")
        try:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(job_failures.main([]), 0)
        finally:
            lock_fh.close()

        # 5. Unwritable report target exits 1 cleanly
        bad_target = self.root / "not_a_dir_file"
        bad_target.write_text("file", encoding="utf-8")
        os.environ["JOB_FAILURES_WORK_DIR"] = str(bad_target)
        self.assertEqual(job_failures.main([]), 1)


if __name__ == "__main__":
    unittest.main()
