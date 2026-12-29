"""Safety regression tests for hands/lib/teeny_hands/listen/cli.py."""

from __future__ import annotations

import unittest

from teeny_hands.listen import cli


class ListenCliSafetyTest(unittest.TestCase):
    def test_topic_rejects_trailing_hyphens_and_preserves_valid_github_topics(self) -> None:
        p = cli.parser()
        for good in ("x", "ai", "ai-agents", "multi-agent-systems", "a" * 50):
            args = p.parse_args(["github", "--topic", good])
            self.assertEqual(args.topic, good)

        for bad in ("agent-", "-agent", "AI-agents", "a" * 51, ""):
            with self.subTest(topic=bad), self.assertRaises(SystemExit):
                p.parse_args(["github", "--topic", bad])

    def test_hn_query_and_bounded_flags_reject_blank_control_and_non_ascii_numbers(self) -> None:
        p = cli.parser()
        for bad_argv in (
            ["hn", "   "],
            ["hn", "teeny\x00"],
            ["scan", "--days", "٢"],
            ["scan", "--max", "1_0"],
            ["scan", "--fresh-hours", "1_0.5"],
            ["scan", "--fresh-hours", "nan"],
            ["scan", "--fresh-hours", "inf"],
        ):
            with self.subTest(argv=bad_argv), self.assertRaises(SystemExit):
                p.parse_args(bad_argv)


if __name__ == "__main__":
    unittest.main()
