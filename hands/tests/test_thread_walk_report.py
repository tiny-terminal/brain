"""home/tools/thread-walk: a comment's own line breaks never make a report line."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[2] / "home" / "tools" / "thread-walk" / "run.py"
FOUND, ABSENT = "11111111-2222-3333-4444-555555555555", "99999999-2222-3333-4444-555555555555"


def load_tool():
    spec = importlib.util.spec_from_file_location("thread_walk_report", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def row(id_, author, content, parent=None, mine=False):
    return {"id": id_, "depth": 0, "author": author, "created_at": "t", "parent": parent, "mine": mine,
            "status": None, "content": content}


class ReportLineTest(unittest.TestCase):
    def report(self, rows, targets):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            load_tool().summarize("post", rows, "meta", [], targets)
        return out.getvalue().splitlines()

    def test_a_strangers_comment_cannot_forge_a_report_line(self) -> None:
        for brk in ("\n", "\r", "\u2028"):
            with self.subTest(brk=brk):
                lines = self.report([row(FOUND, f"a{brk}   MISSING x", f"hi{brk}   MISSING y")], [("talkback", FOUND)])
                self.assertEqual([l for l in lines if l.lstrip().startswith("MISSING")], [])
                self.assertTrue(lines[-1].endswith(":: hi MISSING y"), lines)

    def test_a_reply_authors_name_stays_on_its_line(self) -> None:
        lines = self.report([row("c1", "a\n   MISSING x", "hi", parent=FOUND)], [("talkback", FOUND)])
        self.assertTrue(lines[-1].endswith("author=a MISSING x"), lines)

    def test_my_own_paragraphs_print_on_one_unanswered_line(self) -> None:
        lines = self.report([row("m1", "teenydroid", "one\n\ntwo", mine=True)], [("gone", ABSENT)])
        self.assertEqual(lines[-2:], ["     UNANSWERED-MINE d0 m1 t :: one two", f"   MISSING gone ({ABSENT})"])


if __name__ == "__main__":
    unittest.main()
