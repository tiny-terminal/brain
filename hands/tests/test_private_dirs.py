"""bin/lib/private_dirs.py: a directory I cannot search or write cannot
hold my core's file keyring, however private it is from everyone else."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
import private_dirs  # noqa: E402


class PrivateDirsOwnerAccessTests(unittest.TestCase):
    def _chain(self, root: Path, leaf_mode: int, parent_mode: int = 0o755) -> Path:
        leaf = root / "parent" / "leaf"
        leaf.mkdir(parents=True)
        leaf.parent.chmod(parent_mode)
        leaf.chmod(leaf_mode)
        return leaf

    def test_private_and_usable_leaf_is_clean(self):
        with tempfile.TemporaryDirectory() as tmp:
            leaf = self._chain(Path(tmp), 0o700)
            self.assertEqual(
                [p for p in private_dirs.problems(leaf) if "leaf" in p], [])

    def test_leaf_i_cannot_write_is_a_problem(self):
        # 500 is private (nobody else can write) but I cannot write
        # the keyring into it either; the verdict used to call it fine.
        with tempfile.TemporaryDirectory() as tmp:
            leaf = self._chain(Path(tmp), 0o500)
            try:
                problems = private_dirs.problems(leaf)
            finally:
                leaf.chmod(0o700)
            self.assertTrue(any(
                "does not let me write and search it" in p for p in problems))

    def test_ancestor_i_cannot_search_is_a_problem(self):
        with tempfile.TemporaryDirectory() as tmp:
            leaf = self._chain(Path(tmp), 0o700, parent_mode=0o600)
            try:
                problems = private_dirs.problems(leaf)
            finally:
                leaf.parent.chmod(0o755)
            self.assertTrue(any(
                "does not let me search it" in p for p in problems))


if __name__ == "__main__":
    unittest.main()
