"""hands/lib/teeny_hands/desk.py: the desk settles the report the agent
left and lays out its next task. The report is the agent's own JSON, so a
report nested too deeply is refused like a malformed one, not a crash that
bricks every later desk run on the same file."""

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


def settle(report):
    return {"status": "done", "task_id": report.get("task_id", "t1")}


def claim(turned_away):
    return {"task": None}


class DeskTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ.pop("TEENY_NOW", None)
        hand._ENV_CACHE = None
        self.desk_dir = self.root / "state" / "workbench" / "desk"
        self.desk_dir.mkdir(parents=True)
        (self.desk_dir / "task.json").write_text(json.dumps({"task": None}))

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_deeply_nested_report_is_rejected_not_a_crash(self):
        (self.desk_dir / "task-done.json").write_text("[" * 20000 + "]" * 20000)
        out = desk.run("task", settle, claim, "task-shape")
        self.assertIsNone(out["settled"])
        self.assertIsNotNone(out["rejected"])
        self.assertIn("recursion depth", out["rejected"])
        self.assertFalse((self.desk_dir / "task-done.json").exists())
        self.assertTrue((self.desk_dir / "task-done.rejected.json").exists())

    def test_plain_report_still_settles(self):
        (self.desk_dir / "task-done.json").write_text(
            json.dumps({"task_id": "t1", "status": "done"}))
        out = desk.run("task", settle, claim, "task-shape")
        self.assertEqual(out["settled"], {"status": "done", "task_id": "t1"})
        self.assertIsNone(out["rejected"])


if __name__ == "__main__":
    unittest.main()
