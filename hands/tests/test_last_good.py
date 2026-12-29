"""Regression tests for bin/lib/last_good.py option-flag commits, extra CLI args, and re-promotion fallback reset."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import last_good  # noqa: E402


class LastGoodTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.repo = self.base / "repo"
        self.state = self.base / "state"
        self.repo.mkdir()
        subprocess.run(["git", "-C", str(self.repo), "init", "-q"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "config", "user.email", "t@example.com"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "config", "user.name", "Test"], check=True)
        (self.repo / "f.txt").write_text("v1\n")
        subprocess.run(["git", "-C", str(self.repo), "add", "f.txt"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-q", "-m", "c1"], check=True)
        self.c1 = subprocess.run(["git", "-C", str(self.repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
        (self.repo / "f.txt").write_text("v2\n")
        subprocess.run(["git", "-C", str(self.repo), "commit", "-q", "-am", "c2"], check=True)
        self.c2 = subprocess.run(["git", "-C", str(self.repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()

    def test_record_rejects_leading_dash_git_flags_and_extra_cli_args(self):
        with self.assertRaises(SystemExit):
            last_good.record(self.repo, self.state, "--all")
        self.assertEqual(last_good.main(["record", str(self.repo), str(self.state), self.c1, "gen1", "extra"]), 2)

    def test_fallback_blocked_only_for_same_failed_head_and_repromotion_allows_fallback(self):
        # Promote c1 -> c2 and fall back once to c1.
        last_good.record(self.repo, self.state, self.c1, "gen1")
        ok1, _ = last_good.fallback(self.repo, self.state, "boot failed on c2")
        self.assertTrue(ok1)

        # If a later promotion c1 -> c3 records c1 as last-good again while stale spine-fallback.json
        # still names to=c1 from the old c2 incident, c3 must still be able to fall back to c1!
        (self.repo / "f.txt").write_text("v3\n")
        subprocess.run(["git", "-C", str(self.repo), "commit", "-q", "-am", "c3"], check=True)
        c3 = subprocess.run(["git", "-C", str(self.repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
        self.assertNotEqual(c3, self.c2)
        last_good.record(self.repo, self.state, self.c1, "gen2")
        ok2, detail2 = last_good.fallback(self.repo, self.state, "boot failed on c3")
        self.assertTrue(ok2, detail2)


if __name__ == "__main__":
    unittest.main()
