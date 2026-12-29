"""Regression tests for post-queue empty --queue flag rejection, invisible/C1/surrogate ref guards, UTC offset ordering, and argv sequence validation."""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "home" / "tools" / "post-queue" / "run.py"


def load_tool():
    spec = importlib.util.spec_from_file_location("post_queue_814", TOOL)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class PostQueueCorruptTimesAndQueueFlagTest(unittest.TestCase):
    def setUp(self) -> None:
        self.pq = load_tool()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.q = self.root / "q.jsonl"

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

    def test_empty_or_whitespace_queue_flag_is_rejected_without_touching_default_queue(self) -> None:
        default_q = self.root / "default-post-queue.jsonl"
        with mock.patch.dict(os.environ, {"POST_QUEUE_FILE": str(default_q)}, clear=False):
            for bad_q in ("", "   "):
                code, _, err = self.run_cli(["add", "draft-1", "--queue", bad_q])
                self.assertEqual(code, 1, msg=repr(bad_q))
                self.assertIn("--queue", err)
            self.assertFalse(default_q.exists())

        with mock.patch.dict(os.environ, {"POST_QUEUE_FILE": "   ", "TEENY_CLI": "   "}, clear=False):
            self.assertEqual(self.pq.default_queue_path(), os.path.join("work", "post-queue.jsonl"))
            self.assertEqual(self.pq.resolve_queue_path({}), os.path.join("work", "post-queue.jsonl"))

        spaced_env = str(self.root / "queue.jsonl") + " "
        with mock.patch.dict(os.environ, {"POST_QUEUE_FILE": spaced_env}, clear=False):
            self.assertEqual(self.pq.resolve_queue_path({}), spaced_env)

    def test_c1_controls_invisible_fillers_surrogates_and_non_string_argv_are_rejected(self) -> None:
        for bad_ref in ("\u200b", "\ufeff\u2060", "draft\u0085ref", "draft\u009b2J", "draft\ud800"):
            code, _, _ = self.run_cli(["add", bad_ref, "--queue", str(self.q)])
            self.assertEqual(code, 1, msg=repr(bad_ref))

        for bad_argv in ("next", b"next", [123]):
            code, _, _ = self.run_cli(bad_argv)
            self.assertEqual(code, 1, msg=repr(bad_argv))

    def test_next_orders_non_z_timezone_offsets_by_canonical_utc_instant(self) -> None:
        later_utc = {
            **self.pq.new_entry("notes/later-11z.md", 0, None, self.pq.parse_time("2026-12-27T09:00:00Z")),
            "id": "later11z",
            "ready": "2026-12-27T11:00:00Z",
        }
        earlier_utc_with_offset = {
            **self.pq.new_entry("notes/earlier-10z.md", 0, None, self.pq.parse_time("2026-12-27T09:00:00Z")),
            "id": "early10z",
            "ready": "2026-12-27T12:00:00+02:00",
        }
        self.q.write_text(
            json.dumps(later_utc) + "\n" + json.dumps(earlier_utc_with_offset) + "\n",
            encoding="utf-8",
        )
        code, out, err = self.run_cli(["next", "--queue", str(self.q), "--now", "2026-12-27T12:00:00Z"])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["entry"]["id"], "early10z")

    def test_next_preserves_subsecond_ready_ordering_before_priority_tiebreak(self) -> None:
        earlier_subsec = {
            **self.pq.new_entry("notes/subsec-100ms.md", 0, None, self.pq.parse_time("2026-12-27T10:00:00Z")),
            "id": "sub100ms",
            "ready": "2026-12-27T10:00:00.100000Z",
        }
        later_subsec_higher_prio = {
            **self.pq.new_entry("notes/subsec-900ms.md", 1, None, self.pq.parse_time("2026-12-27T10:00:00Z")),
            "id": "sub900ms",
            "ready": "2026-12-27T10:00:00.900000Z",
        }
        self.q.write_text(
            json.dumps(later_subsec_higher_prio) + "\n" + json.dumps(earlier_subsec) + "\n",
            encoding="utf-8",
        )
        code, out, err = self.run_cli(["next", "--queue", str(self.q), "--now", "2026-12-27T10:00:01Z"])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["entry"]["id"], "sub100ms")


if __name__ == "__main__":
    unittest.main()
