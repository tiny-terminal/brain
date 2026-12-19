"""mind_home.head: the first MOST bytes, never the whole note by accident."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "lib"))

from teeny_hands import mind_home  # noqa: E402


class HeadTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._old = os.environ.get("TEENY_ROOT")
        os.environ["TEENY_ROOT"] = self._tmp.name
        self.addCleanup(self._restore)
        mind_home.write((), "note.md", "abcdef")

    def _restore(self) -> None:
        if self._old is None:
            os.environ.pop("TEENY_ROOT", None)
        else:
            os.environ["TEENY_ROOT"] = self._old

    def test_a_negative_count_is_no_head_not_the_whole_note(self) -> None:
        self.assertIsNone(mind_home.head((), "note.md", most=-1))
        self.assertIsNone(mind_home.head((), "note.md", most=True))
        self.assertEqual(mind_home.head((), "note.md", most=2), "ab")
        self.assertEqual(mind_home.head((), "note.md", most=0), "")


if __name__ == "__main__":
    unittest.main()
