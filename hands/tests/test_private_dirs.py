"""bin/lib/private_dirs.py: the keyring directory rule."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import private_dirs  # noqa: E402


class PathTest(unittest.TestCase):
    def test_dotdot_past_a_link_names_the_folder_the_kernel_opens(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "lexical" / "brain").mkdir(parents=True)
            (root / "real" / "inner").mkdir(parents=True)
            (root / "real" / "brain").mkdir()
            os.symlink(root / "real" / "inner", root / "lexical" / "link")
            given = root / "lexical" / "link" / ".." / "brain"
            self.assertEqual(private_dirs._path(str(given)), given)
            self.assertTrue(any("a symlink" in p for p in private_dirs.problems(private_dirs._path(str(given)))))

    def test_dotdot_past_a_real_folder_still_folds(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "a" / "b").mkdir(parents=True)
            (root / "a" / "brain").mkdir()
            self.assertEqual(private_dirs._path(str(root / "a" / "b" / ".." / "brain")), root / "a" / "brain")


if __name__ == "__main__":
    unittest.main()
