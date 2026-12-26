"""Safety and edge-case tests for teeny_hands.babysit.threads."""

from __future__ import annotations

import unittest

from x import support  # noqa: F401 - puts hands/lib on the path
from teeny_hands import hand
from teeny_hands.babysit import policy, threads


class _FakeGraphQL:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = 0

    def graphql(self, _query: str, _variables: dict):
        idx = min(self.calls, len(self.responses) - 1)
        self.calls += 1
        return self.responses[idx]


def _tier(login: str | None) -> str:
    return policy.OPERATOR if login == "senamakel" else policy.STRANGER


class ThreadsSafetyTest(unittest.TestCase):
    def test_unresolved_rejects_non_dict_graphql_envelopes_and_stalled_cursors(self) -> None:
        for bad in (
            None,
            [],
            {"repository": "bad"},
            {"repository": {"pullRequest": []}},
            {"repository": {"pullRequest": {"reviewThreads": {"nodes": []}}}},
            {"repository": {"pullRequest": {"reviewThreads": {"nodes": [], "pageInfo": None}}}},
            {"repository": {"pullRequest": {"reviewThreads": {"nodes": [], "pageInfo": {}}}}},
            {"repository": {"pullRequest": {"reviewThreads": {"nodes": [], "pageInfo": {"hasNextPage": 1}}}}},
            {"repository": {"pullRequest": {"reviewThreads": {"nodes": [], "pageInfo": "bad"}}}},
        ):
            with self.subTest(payload=bad):
                with self.assertRaises(hand.HandError):
                    threads.unresolved(_FakeGraphQL(bad), "tiny-terminal", "brain", 7, _tier)

        stalled = {
            "repository": {
                "pullRequest": {
                    "reviewThreads": {
                        "pageInfo": {"hasNextPage": True, "endCursor": None},
                        "nodes": [],
                    }
                }
            }
        }
        gh = _FakeGraphQL(stalled)
        with self.assertRaises(hand.HandError):
            threads.unresolved(gh, "tiny-terminal", "brain", 7, _tier)
        self.assertEqual(gh.calls, 1)

    def test_total_count_bool_or_mismatched_fails_closed_as_trusted_and_missing_comment_id_errors(self) -> None:
        for bad_total in (None, False, True, "1", 0, 5):
            payload = {
                "repository": {
                    "pullRequest": {
                        "reviewThreads": {
                            "pageInfo": {"hasNextPage": False},
                            "nodes": [{
                                "id": "PRRT_1",
                                "isResolved": False,
                                "isOutdated": False,
                                "path": "docs/a.md",
                                "line": 3,
                                "opening": {"nodes": [{"id": "C1", "author": {"__typename": "Bot", "login": "coderabbitai"}, "body": "fix"}]},
                                "latest": {"totalCount": bad_total, "nodes": [{"id": "C1", "author": {"__typename": "Bot", "login": "coderabbitai"}, "body": "fix"}]},
                            }],
                        }
                    }
                }
            }
            with self.subTest(totalCount=bad_total):
                got, cut = threads.unresolved(_FakeGraphQL(payload), "tiny-terminal", "brain", 7, _tier)
                self.assertFalse(cut)
                self.assertEqual(got[0]["who"], "trusted")

        missing_total_payload = {
            "repository": {
                "pullRequest": {
                    "reviewThreads": {
                        "pageInfo": {"hasNextPage": False},
                        "nodes": [{
                            "id": "PRRT_2",
                            "isResolved": False,
                            "isOutdated": False,
                            "path": "docs/a.md",
                            "line": 3,
                            "opening": {"nodes": [{"id": "C1", "author": {"__typename": "Bot", "login": "coderabbitai"}, "body": "fix"}]},
                            "latest": {"nodes": [{"id": "C1", "author": {"__typename": "Bot", "login": "coderabbitai"}, "body": "fix"}]},
                        }],
                    }
                }
            }
        }
        got_missing, cut_missing = threads.unresolved(_FakeGraphQL(missing_total_payload), "tiny-terminal", "brain", 7, _tier)
        self.assertFalse(cut_missing)
        self.assertEqual(got_missing[0]["who"], "trusted")

        no_id_payload = {
            "repository": {
                "pullRequest": {
                    "reviewThreads": {
                        "pageInfo": {"hasNextPage": False},
                        "nodes": [{
                            "id": "PRRT_1",
                            "isResolved": False,
                            "opening": {"nodes": [{"id": None, "author": {"__typename": "Bot", "login": "coderabbitai"}, "body": "a"}]},
                            "latest": {"totalCount": 2, "nodes": [
                                {"id": None, "author": {"__typename": "Bot", "login": "coderabbitai"}, "body": "a"},
                                {"id": None, "author": {"__typename": "User", "login": "senamakel"}, "body": "b"},
                            ]},
                        }],
                    }
                }
            }
        }
        with self.assertRaises(hand.HandError):
            threads.unresolved(_FakeGraphQL(no_id_payload), "tiny-terminal", "brain", 7, _tier)

    def test_author_prevents_bot_impersonation_empty_logins_and_double_bot_suffix(self) -> None:
        self.assertIsNone(threads.author({"author": {"__typename": "User", "login": "coderabbitai[bot]"}}))
        self.assertIsNone(threads.author({"author": {"__typename": "Bot", "login": "   "}}))
        self.assertEqual(threads.author({"author": {"__typename": "Bot", "login": "coderabbitai[bot]"}}), "coderabbitai[bot]")
        self.assertEqual(threads.author({"author": {"__typename": "Bot", "login": "coderabbitai"}}), "coderabbitai[bot]")


if __name__ == "__main__":
    unittest.main()
