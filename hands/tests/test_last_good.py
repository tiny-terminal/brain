"""bin/lib/last_good.py: the last-good boot fallback checks out only the
full sha `record` resolved, never whatever string a torn state file holds."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import last_good  # noqa: E402


class FallbackTest(unittest.TestCase):
    def test_a_commit_that_is_not_a_full_sha_is_no_last_good(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, state = Path(tmp) / "root", Path(tmp) / "state"
            root.mkdir(); state.mkdir()
            for commit in ("--help", "main", "abc123", "A" * 40, ""):
                with self.subTest(commit=commit):
                    (state / "last-good").write_text(json.dumps({"commit": commit, "gen": None}))
                    ok, detail = last_good.fallback(root, state, "boot failed")
                    self.assertFalse(ok)
                    self.assertEqual(detail, "no state/last-good")


if __name__ == "__main__":
    unittest.main()
