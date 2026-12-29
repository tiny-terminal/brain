"""Safety regression tests for hands/lib/teeny_hands/hn/cli.py."""

from __future__ import annotations

import unittest

from teeny_hands import hand
from teeny_hands.hn import cli


class HnCliSafetyTest(unittest.TestCase):
    def test_parser_rejects_blank_control_inputs_and_non_ascii_integers(self) -> None:
        p = cli.parser()
        for bad_argv in (
            ["item", "   "],
            ["item", "42\n"],
            ["thread", ""],
            ["user", "   "],
            ["user", "pg\x00"],
            ["search", "   "],
            ["best", "--max", "١٠"],
            ["best", "--max", "1_0"],
            ["thread", "1", "--depth", "١"],
            ["inbox", "--days", "1_0"],
        ):
            with self.subTest(argv=bad_argv), self.assertRaises(SystemExit):
                p.parse_args(bad_argv)

    def test_watch_rejects_whitespace_or_control_char_id(self) -> None:
        p = cli.parser()
        for bad_id in ("   ", "50\n", "50\x00"):
            for action in ("add", "remove"):
                args = p.parse_args(["watch", action, bad_id])
                with self.subTest(action=action, id=bad_id), self.assertRaises(hand.HandError):
                    cli._watch(args, None)


if __name__ == "__main__":
    unittest.main()
