"""Regression tests for post-queue unknown --flag rejection, positional arity checks, and inner event/refusal schema validation."""
from __future__ import annotations

import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "home" / "tools" / "post-queue" / "run.py"


def load_tool():
    spec = importlib.util.spec_from_file_location("post_queue_808", TOOL)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class PostQueueFlagsAndEventsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.pq = load_tool()
        self._tmp = tempfile.TemporaryDirectory()
        self.q = Path(self._tmp.name) / "q.jsonl"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        try:
            with redirect_stdout(out), redirect_stderr(err):
                code = self.pq.main(argv)
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
        return code, out.getvalue(), err.getvalue()

    def test_unknown_double_dash_flags_fail_unless_escaped_after_separator(self) -> None:
        for argv in (
            ["add", "draft-1", "--expire", "2026-12-28T00:00:00Z", "--queue", str(self.q)],
            ["stats", "--day", "7", "--queue", str(self.q)],
            ["next", "--bogus", "--queue", str(self.q)],
        ):
            code, _, err = self.run_cli(argv)
            self.assertEqual(code, 1, msg=repr(argv))
            self.assertIn("unknown flag", err)

        code, out, _ = self.run_cli(["--queue", str(self.q), "add", "--", "--literal-ref"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["entry"]["ref"], "--literal-ref")

    def test_blank_or_control_refs_and_extra_positional_args_are_rejected(self) -> None:
        for bad_ref in ("", "   ", "draft\n1", "draft\x001"):
            code, _, _ = self.run_cli(["add", bad_ref, "--queue", str(self.q)])
            self.assertEqual(code, 1, msg=repr(bad_ref))

        code, out, _ = self.run_cli(["add", "draft-ok", "-2", "--queue", str(self.q)])
        self.assertEqual(code, 0)
        entry_id = json.loads(out)["entry"]["id"]

        for bad_argv in (
            ["add", "d2", "0", "2026-12-28T00:00:00Z", "extra", "--queue", str(self.q)],
            ["next", "--now", "2026-12-27T01:00:00Z", "2026-12-27T02:00:00Z", "--queue", str(self.q)],
            ["refused", entry_id, "--reason", "gap", "cap", "--queue", str(self.q)],
            ["sent", entry_id, "second-id", "--queue", str(self.q)],
            ["stats", "2026-12-27T00:00:00Z", "extra", "--queue", str(self.q)],
        ):
            code, _, _ = self.run_cli(bad_argv)
            self.assertEqual(code, 1, msg=repr(bad_argv))

    def test_without_item_1_stats_has_no_depth_and_text_file_add_stages_nothing(self) -> None:
        # The mind's post-queue stock line treats a stats output with no depth
        # key as low depth. Until item 1 merges, `add --text-file` is a usage
        # error and must leave the queue untouched, never a text-less entry.
        code, out, _ = self.run_cli(["stats", "--queue", str(self.q)])
        self.assertEqual(code, 0)
        self.assertNotIn("depth", json.loads(out))
        draft = Path(self._tmp.name) / "draft.txt"
        draft.write_text("a gm-shaped original", encoding="utf-8")
        code, _, err = self.run_cli(["add", "--text-file", str(draft), "--queue", str(self.q)])
        self.assertEqual(code, 1)
        self.assertIn("--text-file", err)
        self.assertFalse(self.q.exists())

    def test_corrupt_event_fields_or_negative_refusal_count_exit_2(self) -> None:
        base = self.pq.new_entry("draft-1", 0, None, self.pq.parse_time("2026-12-27T00:00:00Z"))
        bad_rows = [
            {**base, "refusal_count": -1},
            {**base, "id": "   "},
            {**base, "events": [{"result": "carried", "at": 12345}]},
            {**base, "events": [{"result": 99, "at": "2026-12-27T00:00:00Z"}]},
            {**base, "refusals": [{"reason": ["gap"], "at": "2026-12-27T00:00:00Z"}]},
        ]
        for row in bad_rows:
            self.q.write_text(json.dumps(row) + "\n", encoding="utf-8")
            code, _, _ = self.run_cli(["stats", "--days", "7", "--queue", str(self.q)])
            self.assertEqual(code, 2, msg=repr(row))


if __name__ == "__main__":
    unittest.main()
