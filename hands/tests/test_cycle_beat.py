"""bin/lib/cycle_beat.py: my cycle heartbeats. The time a heartbeat
carries is when the job ran, whatever else its record says."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import cycle_beat  # noqa: E402

#: 2026-01-01T00:00:00Z, the tests' clock.
NOW = 1767225600.0


class WriteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = {"TEENY_STATE": self.tmp.name, "EVOLVE_NOW": str(NOW)}
        patcher = unittest.mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_a_record_cannot_replace_the_heartbeat_time(self):
        # A record carrying its own "at" used to win over the job's
        # time: a stale one made a fresh run read as stale, and a
        # future one would read as on time however long cron stopped.
        for carried in ("2000-01-01T00:00:00Z", "2999-01-01T00:00:00Z"):
            with self.subTest(carried=carried):
                cycle_beat.write(True, {"ok": True, "at": carried})
                written = json.loads(cycle_beat.path(True).read_text())
                self.assertEqual(written["at"], "2026-01-01T00:00:00Z")
                self.assertTrue(written["ok"])
                self.assertEqual(cycle_beat.read_at(True), NOW)

    def test_a_plain_record_still_carries_the_run_time(self):
        cycle_beat.write(False, {"ok": True})
        self.assertEqual(cycle_beat.read_at(False), NOW)


if __name__ == "__main__":
    unittest.main()
