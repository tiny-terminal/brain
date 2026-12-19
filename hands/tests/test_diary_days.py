"""The public diary's source pages (bin/lib/diary_days.py): only the finished
days bin/reflect wrote in state/diary/ are published, hash-chained, in public.
A link left there is not one of those pages."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))

import diary_days  # noqa: E402
from teeny_hands import hand  # noqa: E402


class SourcePages(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = "1789369200"  # 2026-09-14T07:00:00Z
        hand._ENV_CACHE = None
        self.diary = self.root / "state" / "diary"
        self.diary.mkdir(parents=True)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_a_linked_page_is_not_a_finished_day(self):
        (self.diary / "2026-09-13.md").write_text("a real page\n")
        outside = self.root / "outside.md"
        outside.write_text("not a diary page\n")
        (self.diary / "2026-09-12.md").symlink_to(outside)
        self.assertEqual([date for date, _ in diary_days.source_pages()], ["2026-09-13"])

    def test_a_linked_diary_folder_holds_no_pages(self):
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "2026-09-13.md").write_text("a real page\n")
        self.diary.rmdir()
        self.diary.symlink_to(elsewhere)
        self.assertEqual(diary_days.source_pages(), [])


if __name__ == "__main__":
    unittest.main()
