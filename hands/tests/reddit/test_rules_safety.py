"""Regression tests for hands/lib/teeny_hands/reddit/rules.py."""

from __future__ import annotations

import unittest

from teeny_hands import hand
from teeny_hands.reddit import rules

from . import support


class RedditRulesSafetyTest(support.Scratch):
    def test_subreddit_rejects_double_prefix_and_username_handles_u_prefixes(self):
        with self.assertRaises(hand.HandError):
            rules.subreddit("/r/r/AI_Agents")
        self.assertEqual(rules.subreddit("/r/AI_Agents"), "AI_Agents")
        self.assertEqual(rules.subreddit("r/AI_Agents"), "AI_Agents")

        self.assertEqual(rules.username("U/TeenyBot"), "TeenyBot")
        self.assertEqual(rules.username("/u/TeenyBot"), "TeenyBot")
        with self.assertRaises(hand.HandError):
            rules.username("/u/u/TeenyBot")

    def test_permalink_rejects_empty_slug_before_comment_and_control_chars(self):
        for bad in (
            "https://old.reddit.com/r/AI_Agents/comments/abc123//def456/",
            "https://old.reddit.com/r/AI_Agents/comments/abc123/title\n/def456/",
            "https://old.reddit.com/r/AI_Agents/comments/abc123/?q=1\nx",
        ):
            with self.subTest(url=bad):
                with self.assertRaises(hand.HandError):
                    rules.permalink(bad)

    def test_check_ramp_blocks_nan_inf_and_non_numeric_age_or_karma(self):
        for bad_account in (
            {"age_days": float("nan"), "karma_comment": 100},
            {"age_days": float("inf"), "karma_comment": 100},
            {"age_days": "nan", "karma_comment": 100},
            {"age_days": -1, "karma_comment": 100},
            {"age_days": True, "karma_comment": 100},
            {"age_days": 10, "karma_comment": True},
            {"age_days": 10, "karma_comment": "bad"},
        ):
            with self.subTest(account=bad_account):
                with self.assertRaises(hand.Refused) as ctx:
                    rules.check_ramp(bad_account)
                self.assertEqual(ctx.exception.detail["rule"], "ramp")

    def test_check_cap_rejects_non_positive_or_bool_adding(self):
        conn = rules.db()
        try:
            for bad in (0, -5, True, False, "1"):
                with self.subTest(adding=bad):
                    with self.assertRaises(hand.HandError):
                        rules.check_cap(conn, "comment", adding=bad)  # type: ignore[arg-type]
        finally:
            conn.close()

    def test_check_vote_blocks_self_upvote_regardless_of_u_prefix_form(self):
        link = "https://old.reddit.com/r/AI_Agents/comments/abc123/title/"
        self.seen(link, author="/u/TeenyBot")
        conn = rules.db()
        try:
            for handle in ("TeenyBot", "u/TeenyBot", "/u/TeenyBot", "U/teenybot"):
                with self.subTest(handle=handle):
                    with self.assertRaises(hand.Refused) as ctx:
                        rules.check_vote(conn, "t3_abc123", handle)
                    self.assertEqual(ctx.exception.detail["rule"], "own")
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
