"""Safety regression tests for hands/lib/teeny_hands/mail/cli.py."""

from __future__ import annotations

import unittest

from teeny_hands import hand
from teeny_hands.mail import cli


class MailCliSafetyTest(unittest.TestCase):
    def test_parser_rejects_blank_control_ids_unknown_request_status_and_unicode_ints(self) -> None:
        p = cli.parser()
        for bad_argv in (
            ["get", "   "],
            ["get", "<m1\n@x>"],
            ["thread", ""],
            ["mark", "   ", "--status", "replied"],
            ["requests", "--status", "not_a_real_status"],
            ["list", "--max", "١٠"],
            ["list", "--max", "1_0"],
            ["codes", "--since-minutes", "1_5"],
            ["codes", "--from-domain", "   "],
        ):
            with self.subTest(argv=bad_argv), self.assertRaises(SystemExit):
                p.parse_args(bad_argv)

        ok = p.parse_args(["requests", "--status", "pending"])
        self.assertEqual(ok.status, "pending")

    def test_contacts_rejects_whitespace_or_control_char_email(self) -> None:
        p = cli.parser()
        for bad_email in ("   ", "a@b.example\n", "a\x00@b.example"):
            args = p.parse_args(["contacts", "add", bad_email, "--kind", "vendor"])
            with self.subTest(email=bad_email), self.assertRaises(hand.HandError):
                cli._contacts(args, None)


if __name__ == "__main__":
    unittest.main()
