"""Safety tests for hands/lib/teeny_hands/babysit/cli.py."""

from __future__ import annotations

import unittest

from teeny_hands.babysit import cli


class BabysitCliSafety760Test(unittest.TestCase):
    def test_bounded_accepts_valid_ascii_ints_and_rejects_unicode_underscores_newlines_and_huge_digits(self) -> None:
        p = cli.parser()
        args = p.parse_args(["audit", "tiny-terminal/brain", "42"])
        self.assertEqual((args.repo, args.number), ("tiny-terminal/brain", 42))

        q_args = p.parse_args(["queue", "--repo", "tiny-terminal/brain", "--max", "100"])
        self.assertEqual((q_args.repo, q_args.max), ("tiny-terminal/brain", 100))

        huge = "9" * 5000
        for bad_argv in (
            ["queue", "--max", "٢٠"],
            ["queue", "--max", "2_0"],
            ["queue", "--max", "20\n"],
            ["queue", "--max", "+20"],
            ["queue", "--max", "0"],
            ["queue", "--max", "101"],
            ["queue", "--max", huge],
            ["audit", "tiny-terminal/brain", "١"],
            ["audit", "tiny-terminal/brain", huge],
            ["injections", "--days", "366"],
            ["audits", "--max", "-1"],
            ["sweep", "--max", "0"],
        ):
            with self.subTest(argv=bad_argv), self.assertRaises(SystemExit):
                p.parse_args(bad_argv)

    def test_repo_argument_rejects_dot_segments_control_chars_and_malformed_slugs(self) -> None:
        p = cli.parser()
        for bad_repo in (
            "",
            "   ",
            "onlyowner",
            "a/b/c",
            "../brain",
            "tiny-terminal/..",
            "./brain",
            "tiny-terminal/.",
            "tiny-terminal/brain\n",
            "tiny-terminal/br\x00ain",
            "tiny-terminal/br\u0085ain",
            "a/" + ("b" * 150),
        ):
            with self.subTest(repo=bad_repo):
                with self.assertRaises(SystemExit):
                    p.parse_args(["audit", bad_repo, "1"])
                with self.assertRaises(SystemExit):
                    p.parse_args(["queue", "--repo", bad_repo])


if __name__ == "__main__":
    unittest.main()
