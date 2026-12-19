"""bin/lib/private_dirs.py: the keyring directory check, and --fix, which
removes group/other write from DIR up to STOP. An empty DIR or STOP (an
unset shell variable) must be a usage error: abspath("") is the working
directory, so --fix "" tightened the cwd nobody named, and an empty STOP
widened the fix up to the cwd."""

import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import private_dirs  # noqa: E402


def mode(path: Path) -> int:
    return stat.S_IMODE(path.lstat().st_mode)


class EmptyPathTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        os.chmod(self.root, 0o775)
        self.cwd = os.getcwd()
        os.chdir(self.root)

    def tearDown(self):
        os.chdir(self.cwd)
        self.tmp.cleanup()

    def test_an_empty_directory_is_refused_not_read_as_the_cwd(self):
        self.assertEqual(private_dirs.main([""]), 2)
        self.assertEqual(private_dirs.main(["--fix", ""]), 2)
        self.assertEqual(mode(self.root), 0o775)

    def test_an_empty_stop_does_not_widen_the_fix_to_the_cwd(self):
        brain = self.root / "brain"
        brain.mkdir()
        os.chmod(brain, 0o775)
        self.assertEqual(private_dirs.main(["--fix", str(brain), ""]), 2)
        self.assertEqual(mode(brain), 0o775)
        self.assertEqual(mode(self.root), 0o775)


if __name__ == "__main__":
    unittest.main()
