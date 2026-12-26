"""bin/lib/live_checkout.py: prepare() switches a detached HEAD back onto
main before verifying that HEAD can fast-forward to the target SHA."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_HANDS_DIR = next(p for p in Path(__file__).resolve().parents if p.name == "hands")
_REPO = _HANDS_DIR.parent
sys.path.insert(0, str(_REPO / "bin" / "lib"))

import live_checkout  # noqa: E402


def _git(cwd: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(cwd), "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
        text=True,
    ).strip()


class PrepareDetachedHeadTest(unittest.TestCase):
    def test_detached_head_switches_to_main_before_ancestry_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _git(repo, "init", "-b", "main")
            (repo / "f.txt").write_text("base\n")
            _git(repo, "add", "f.txt")
            _git(repo, "commit", "-m", "base")
            base = _git(repo, "rev-parse", "HEAD")

            # Advance main onto a commit that diverges from target.
            (repo / "f.txt").write_text("main-diverged\n")
            _git(repo, "commit", "-am", "main-diverged")

            # Create target branching off base (not descending from main).
            _git(repo, "checkout", "-q", "-b", "target", base)
            (repo / "f.txt").write_text("target\n")
            _git(repo, "commit", "-am", "target")
            target = _git(repo, "rev-parse", "HEAD")

            # Detach HEAD at base: base IS an ancestor of target, but main is NOT.
            _git(repo, "checkout", "-q", "--detach", base)
            head, err = live_checkout.prepare(repo, target)
            self.assertIsNone(head)
            self.assertIn("cannot fast-forward", err or "")


if __name__ == "__main__":
    unittest.main()
