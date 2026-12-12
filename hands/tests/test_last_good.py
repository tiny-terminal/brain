"""bin/lib/last_good.py: the last-good boot reads its state files as no
state at all when they are torn or hand-edited into the wrong shape, and
only ever checks out the full commit id `record` wrote."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import last_good  # noqa: E402


class ReadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_state_file_nested_too_deeply_is_no_state_not_a_crash(self):
        path = self.state / "last-good"
        path.write_text("[" * 10000 + "]" * 10000, encoding="utf-8")
        self.assertIsNone(last_good._read(path))

    def test_only_a_full_commit_id_is_a_last_good(self):
        for commit in ("--orphan", "main", "abc123", "A" * 40, 42, None):
            with self.subTest(commit=commit):
                (self.state / "last-good").write_text(
                    json.dumps({"commit": commit}), encoding="utf-8")
                self.assertEqual(last_good.fallback(self.state, self.state, "test"),
                                 (False, "no state/last-good"))

    def test_a_full_commit_id_passes_the_gate(self):
        (self.state / "last-good").write_text(
            json.dumps({"commit": "a" * 40}), encoding="utf-8")
        ok, detail = last_good.fallback(self.state, self.state, "test")
        self.assertFalse(ok)
        self.assertIn("is not a git checkout", detail)


if __name__ == "__main__":
    unittest.main()
