"""I refuse extra record arguments instead of writing my boot record anyway."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import last_good  # noqa: E402


class RecordArgsTest(unittest.TestCase):
    def test_extra_record_arguments_are_refused_and_nothing_is_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "root"
            state = Path(tmp) / "state"
            root.mkdir()
            # A sixth word is not part of `record ROOT STATE COMMIT [GEN]`:
            # I answer with the usage error and write no last-good record,
            # instead of silently dropping the extra word and recording.
            code = last_good.main(
                ["record", str(root), str(state), "HEAD", "gen-1", "extra"]
            )
            self.assertEqual(code, 2)
            self.assertFalse((state / "last-good").exists())


if __name__ == "__main__":
    unittest.main()
