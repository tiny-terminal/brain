"""Regression tests for hands/lib/teeny_hands/gh/gitpush.py."""

from __future__ import annotations

import unittest
from unittest import mock

from teeny_hands import hand
from teeny_hands.gh import gitpush


class GitPushSafetyTest(unittest.TestCase):
    def test_remote_url_rejects_unsafe_bases_and_path_traversal_segments(self):
        for bad_base in (
            "ext::sh -c id",
            "http://github.com",
            "ssh://git@github.com",
            "https:///repo",
            "https://user:pass@github.com",
            "https://@github.com",
            "https://github.com?x=1",
            "https://github.com#frag",
            "https://github.com?",
            "https://github.com:99999",
            "http://[not-an-ip]",
            "https://github.com\n",
            "file://evil.example/tmp/remotes",
        ):
            with self.subTest(base=bad_base), mock.patch.object(hand, "setting", return_value=bad_base):
                with self.assertRaises(hand.HandError):
                    gitpush.remote_url("teeny", "repo")

        with mock.patch.object(hand, "setting", return_value="https://github.com"):
            self.assertEqual(gitpush.remote_url("teeny", "repo"), "https://github.com/teeny/repo.git")
            self.assertEqual(gitpush.remote_url("teeny", "a..b"), "https://github.com/teeny/a..b.git")
            for bad_owner, bad_name in (
                ("../other", "repo"),
                ("teeny", "../secret"),
                ("-flag", "repo"),
                ("teeny/sub", "repo"),
                (".", "repo"),
                ("..", "repo"),
                ("teeny", ".."),
                ("", "repo"),
            ):
                with self.subTest(owner=bad_owner, name=bad_name):
                    with self.assertRaises(hand.HandError):
                        gitpush.remote_url(bad_owner, bad_name)

        with mock.patch.object(hand, "setting", return_value="file:///tmp/remotes"):
            self.assertEqual(gitpush.remote_url("teeny", "repo"), "file:///tmp/remotes/teeny/repo.git")

    def test_branch_rejects_newlines_dot_segments_and_nested_lock(self):
        self.assertEqual(gitpush.branch("main"), "main")
        self.assertEqual(gitpush.branch("fix/a-b_1.2"), "fix/a-b_1.2")
        for bad in ("main\n", ".", ".hidden", "a/.hidden", "a.lock/b", "a.", "a/b.lock"):
            with self.subTest(bad=bad):
                with self.assertRaises(hand.HandError):
                    gitpush.branch(bad)


if __name__ == "__main__":
    unittest.main()
