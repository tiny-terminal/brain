"""Edge-case regression tests for home/tools/changed-since/run.py."""
from __future__ import annotations

import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "home" / "tools" / "changed-since" / "run.py"
SPEC = importlib.util.spec_from_file_location("changed_since_edge", TOOL)
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)


class ChangedSinceEdgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_split_flags_refuses_missing_or_empty_values(self):
        for bad in (
            ["foo", "--min-gap", "--due"],
            ["stats", "--hours", "--now", "2026-12-23T00:00:00Z"],
            ["foo", "--state-dir", "", "--due"],
            ["foo", "--now", "--state-dir", str(self.dir), "--due"],
        ):
            with self.assertRaisesRegex(ValueError, "needs a value", msg=repr(bad)):
                mod.split_flags(bad)
            err = io.StringIO()
            with redirect_stderr(err):
                rc = mod.main(bad)
            self.assertEqual(rc, 2, bad)
            self.assertIn("needs a value", err.getvalue(), bad)

    def test_load_state_accepts_bom_and_rejects_nan_or_oversize(self):
        state = {"hash": "abc", "gap_seconds": 3600, "next_at": "2026-12-23T10:00:00Z"}
        bom_path = self.dir / "bom.json"
        bom_path.write_bytes(b"\xef\xbb\xbf" + json.dumps(state).encode("utf-8"))
        loaded = mod.load_state(bom_path)
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded["hash"], "abc")

        nan_path = self.dir / "nan.json"
        nan_path.write_text('{"hash": "abc", "gap_seconds": NaN, "next_at": "2026-12-23T10:00:00Z"}', encoding="utf-8")
        self.assertIsNone(mod.load_state(nan_path))

        big_path = self.dir / "big.json"
        big_path.write_bytes(b" " * 70000)
        self.assertIsNone(mod.load_state(big_path))

    def test_command_stats_requires_ascii_hours_and_reads_bom_log(self):
        for bad in ("\u0664\u0668", "4_8", "+12"):
            err = io.StringIO()
            with redirect_stderr(err):
                rc = mod.main(["stats", "--hours", bad, "--state-dir", str(self.dir), "--now", "2026-12-23T12:00:00Z"])
            self.assertEqual(rc, 2, bad)

        entry = {"at": "2026-12-23T11:00:00Z", "name": "feed", "kind": "read", "changed": True, "next_at": "2026-12-23T13:00:00Z"}
        (self.dir / "log.jsonl").write_bytes(b"\xef\xbb\xbf" + (json.dumps(entry) + "\n").encode("utf-8"))
        out = io.StringIO()
        with redirect_stdout(out):
            rc = mod.main(["stats", "--hours", "24", "--state-dir", str(self.dir), "--now", "2026-12-23T12:00:00Z"])
        self.assertEqual(rc, 0)
        got = json.loads(out.getvalue().strip())
        self.assertEqual(got["checks_made"], 1)
        self.assertEqual(got["changed"], 1)

    def test_append_log_separates_unterminated_existing_line(self):
        log_file = self.dir / "log.jsonl"
        first = {"at": "2026-12-23T10:00:00Z", "name": "feed", "kind": "read", "changed": True}
        log_file.write_text(json.dumps(first), encoding="utf-8")  # intentionally no trailing newline
        mod.append_log(self.dir, {"at": "2026-12-23T11:00:00Z", "name": "feed", "kind": "due", "due": False})
        lines = log_file.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(json.loads(lines[0])["kind"], "read")
        self.assertEqual(json.loads(lines[1])["kind"], "due")


if __name__ == "__main__":
    unittest.main()
