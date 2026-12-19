"""A desk report that names a key twice is turned away, not settled on
its last value (desk.py): the first value must not be silently dropped,
and an ambiguous offer must not discard a report as idle."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from teeny_hands import desk


class DeskDuplicateKeyTest(unittest.TestCase):
    def run_desk(self, report: str, offer: str | None = None):
        settled: list = []
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "task-done.json").write_text(report)
            if offer is not None:
                (folder / "task.json").write_text(offer)
            with mock.patch.object(desk, "folder", lambda: folder), \
                    mock.patch.object(desk, "_tell_the_mind", lambda *a: None), \
                    mock.patch.object(desk, "_relative", lambda p: p.name):
                result = desk.run(
                    "task",
                    lambda report: settled.append(report) or {"task_id": report.get("task_id"), "status": "done"},
                    lambda turned_away: {"task": None},
                    "shape",
                )
            rejected = folder / "task-done.rejected.json"
            return result, settled, rejected.exists()

    def test_a_report_that_names_a_key_twice_is_turned_away(self):
        result, settled, rejected = self.run_desk('{"task_id": 1, "task_id": 2, "status": "done"}')
        self.assertEqual(settled, [])
        self.assertIsNone(result["settled"])
        self.assertIn("duplicate key 'task_id'", result["rejected"])
        self.assertTrue(rejected)

    def test_a_nested_value_that_names_a_key_twice_is_turned_away(self):
        result, settled, rejected = self.run_desk('{"task_id": 1, "detail": {"ok": false, "ok": true}}')
        self.assertEqual(settled, [])
        self.assertIn("duplicate key 'ok'", result["rejected"])
        self.assertTrue(rejected)

    def test_an_ambiguous_offer_does_not_discard_an_idle_report(self):
        # The offer names task twice, ending in null: read as its last
        # value it would discard the report as "nothing to do".
        result, settled, rejected = self.run_desk(
            '{"task_id": null}', offer='{"task": {"id": 1}, "task": null}')
        self.assertIsNone(result["discarded"])
        self.assertEqual(len(settled), 1)

    def test_a_report_with_no_repeated_key_still_settles(self):
        result, settled, rejected = self.run_desk('{"task_id": 1, "status": "done"}')
        self.assertEqual(settled, [{"task_id": 1, "status": "done"}])
        self.assertIsNone(result["rejected"])
        self.assertFalse(rejected)


if __name__ == "__main__":
    unittest.main()
