"""hands/babysit: the review threads a pull request's author owes an answer
(babysit/threads.py). A page that says there is a next page but gives no new
cursor to reach it is not read again and again: nothing read is not nothing
open, and the same threads five times over are not five times the threads."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))

from teeny_hands import hand  # noqa: E402
from teeny_hands.babysit import threads  # noqa: E402


def page(info):
    return {"repository": {"pullRequest": {"reviewThreads": {"nodes": [], "pageInfo": info}}}}


class FakeGh:
    def __init__(self, answers):
        self.answers = list(answers)
        self.asked = []

    def graphql(self, query, variables):
        self.asked.append(variables["after"])
        return self.answers.pop(0)


class ThreadsTest(unittest.TestCase):
    def read(self, gh):
        return threads.unresolved(gh, "tiny-terminal", "brain", 7, lambda login: "stranger")

    def test_a_next_page_with_no_cursor_is_not_this_page_again(self):
        for cursor in (None, "", 7):
            gh = FakeGh([page({"hasNextPage": True, "endCursor": cursor})])
            with self.assertRaises(hand.HandError):
                self.read(gh)
            self.assertEqual(gh.asked, [None])

    def test_a_next_page_with_the_same_cursor_is_not_this_page_again(self):
        gh = FakeGh([page({"hasNextPage": True, "endCursor": "c1"}),
                     page({"hasNextPage": True, "endCursor": "c1"})])
        with self.assertRaises(hand.HandError):
            self.read(gh)
        self.assertEqual(gh.asked, [None, "c1"])

    def test_a_torn_page_is_no_list_not_a_crash(self):
        for answer in ([], {"repository": "brain"},
                       {"repository": {"pullRequest": "seven"}},
                       page("yes")):
            with self.assertRaises(hand.HandError):
                self.read(FakeGh([answer]))

    def test_pages_with_cursors_are_read_once_each(self):
        gh = FakeGh([page({"hasNextPage": True, "endCursor": "c1"}),
                     page({"hasNextPage": False, "endCursor": "c2"})])
        self.assertEqual(self.read(gh), ([], False))
        self.assertEqual(gh.asked, [None, "c1"])


if __name__ == "__main__":
    unittest.main()
