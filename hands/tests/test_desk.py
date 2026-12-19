"""teeny_hands.desk: a settled report is told to the mind's inbox, and
that side channel failing never fails the desk pass itself."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "lib"))

from teeny_hands import desk, hand  # noqa: E402


class DeskTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        hand._ENV_CACHE = None

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_a_detail_json_cannot_write_does_not_stop_the_next_offer(self):
        folder = desk.folder()
        (folder / "task-done.json").write_text(json.dumps({"task_id": 1}))
        out = desk.run(
            "task",
            lambda report: {"task_id": 1, "status": "done", "paths": {"/somewhere"}},
            lambda turned_away: {"task": None},
            "{task_id, status}",
        )
        self.assertEqual(out["settled"]["status"], "done")
        self.assertIsNone(out["offered"])
        offer = json.loads((folder / "task.json").read_text())
        self.assertIsNone(offer["task"])
        self.assertFalse((folder / "task-done.json").exists())


if __name__ == "__main__":
    unittest.main()
