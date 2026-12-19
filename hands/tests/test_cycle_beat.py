"""bin/lib/cycle_beat.py: a heartbeat is stamped when it is written; a
record carrying its own `at` cannot move that stamp."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import cycle_beat  # noqa: E402


class WriteTest(unittest.TestCase):
    def test_the_records_own_at_does_not_override_the_heartbeat(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"TEENY_STATE": tmp, "EVOLVE_NOW": "1797465600"}  # 2026-12-17T00:00:00Z
            with mock.patch.dict(os.environ, env):
                cycle_beat.write(True, {"at": "2020-01-01T00:00:00Z", "ok": True})
                got = json.loads((Path(tmp) / "cycles" / "last.json").read_text())
            self.assertEqual(got["at"], "2026-12-17T00:00:00Z")
            self.assertTrue(got["ok"])


if __name__ == "__main__":
    unittest.main()
