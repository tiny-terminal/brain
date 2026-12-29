"""Safety regression tests for hands/lib/teeny_hands/reddit/cli.py."""

from __future__ import annotations

import unittest

from teeny_hands import hand
from teeny_hands.reddit import cli


class RedditCliSafetyTest(unittest.TestCase):
    def test_merged_does_not_clobber_stdin_fields_with_whitespace_only_flags(self) -> None:
        merged = cli._merged({"subreddit": "AI_Agents", "title": "real title"}, subreddit="   ", title="")
        self.assertEqual(merged, {"subreddit": "AI_Agents", "title": "real title"})

    def test_upvote_and_signup_reject_whitespace_only_arguments(self) -> None:
        p = cli.parser()
        up_args = p.parse_args(["upvote", "   "])
        with self.assertRaises(hand.HandError):
            cli._upvote(up_args, None)

        sign_args = p.parse_args(["signup", "--username", "   "])
        with self.assertRaises(hand.HandError):
            cli._signup(sign_args, None)

    def test_bounded_flags_reject_unicode_digits_and_underscores(self) -> None:
        p = cli.parser()
        for bad_argv in (
            ["feed", "--max", "١٠"],
            ["feed", "--max", "1_0"],
            ["seen", "--max", "2_5"],
        ):
            with self.subTest(argv=bad_argv), self.assertRaises(SystemExit):
                p.parse_args(bad_argv)


if __name__ == "__main__":
    unittest.main()
