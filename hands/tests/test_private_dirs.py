"""bin/lib/private_dirs.py: the keyring folder check and its --fix.

--fix tightens the folder and its ancestors up to STOP. It must
never tighten through a linked component: that chmod lands on a
folder outside the tree being fixed.
"""

from __future__ import annotations

import stat
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import private_dirs  # noqa: E402


class Fix(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def mode(self, path):
        return stat.S_IMODE(path.lstat().st_mode)

    def test_tightens_the_folder_and_ancestors_up_to_stop(self):
        deep = self.root / "state" / "brain"
        deep.mkdir(parents=True)
        for folder in (self.root, self.root / "state", deep):
            folder.chmod(0o775)
        fixed = private_dirs.fix(deep, self.root)
        self.assertEqual(
            fixed,
            [str(self.root), str(self.root / "state"), str(deep)])
        for folder in (self.root, self.root / "state", deep):
            self.assertEqual(self.mode(folder), 0o755)

    def test_a_linked_component_is_not_tightened_through(self):
        outside = self.root / "outside"
        secrets = outside / "secrets"
        secrets.mkdir(parents=True)
        secrets.chmod(0o775)
        tree = self.root / "tree"
        tree.mkdir()
        tree.chmod(0o775)
        (tree / "link").symlink_to(outside, target_is_directory=True)
        fixed = private_dirs.fix(tree / "link" / "secrets", tree)
        self.assertEqual(fixed, [str(tree)])
        self.assertEqual(self.mode(tree), 0o755)
        # The folder the link names was never mine to tighten.
        self.assertEqual(self.mode(secrets), 0o775)


if __name__ == "__main__":
    unittest.main()
