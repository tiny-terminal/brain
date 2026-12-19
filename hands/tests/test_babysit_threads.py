"""teeny_hands.babysit.threads: a torn GraphQL answer is an error, not a crash
or a claim that no review threads are open."""

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "lib"))

from teeny_hands import hand  # noqa: E402
from teeny_hands.babysit import threads  # noqa: E402


class FakeGh:
    def __init__(self, answer):
        self.answer = answer

    def graphql(self, query, variables):
        return self.answer


def page(**over):
    return {"repository": {"pullRequest": {"reviewThreads": {
        "nodes": [], "pageInfo": {"hasNextPage": False, "endCursor": None}, **over}}}}


class TornAnswer(unittest.TestCase):
    def test_a_torn_answer_is_a_hand_error_not_a_crash(self):
        for answer in ([], "nope", {"repository": []},
                       {"repository": {"pullRequest": "nope"}},
                       page(pageInfo="nope"), page(pageInfo=None)):
            with self.assertRaises(hand.HandError, msg=repr(answer)):
                threads.unresolved(FakeGh(answer), "tiny-terminal", "brain", 1, lambda login: "stranger")

    def test_a_whole_empty_page_is_no_threads_and_no_more(self):
        self.assertEqual(
            threads.unresolved(FakeGh(page()), "tiny-terminal", "brain", 1, lambda login: "stranger"),
            ([], False))


if __name__ == "__main__":
    unittest.main()
