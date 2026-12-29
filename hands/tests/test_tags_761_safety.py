"""Safety regression tests for hands/lib/teeny_hands/tags.py."""
from __future__ import annotations

import unittest

from teeny_hands import hand, tags


class Tags761SafetyTest(unittest.TestCase):
    def test_split_accepts_valid_tags_and_strips_spaces(self) -> None:
        rest, got = tags.split({"text": "gm", "format": "  Finding_1 ", "experiment": " 42 "})
        self.assertEqual(rest, {"text": "gm"})
        self.assertEqual(got, {"format": "finding_1", "experiment": 42})
        max_id = 9223372036854775807
        self.assertEqual(tags.split({"experiment": max_id})[1]["experiment"], max_id)
        self.assertEqual(tags.split({"experiment": str(max_id)})[1]["experiment"], max_id)

    def test_split_rejects_control_chars_and_newlines_in_format(self) -> None:
        for bad_fmt in ("\x1ffinding\x1e", "finding\n", "finding\x85", "finding\ud800", "", "1bad", "a" * 33):
            with self.subTest(fmt=repr(bad_fmt)):
                with self.assertRaises(hand.HandError):
                    tags.split({"format": bad_fmt})

    def test_split_rejects_sqlite_overflow_non_ascii_leading_zero_and_huge_experiment_ids(self) -> None:
        for bad_exp in (0, -1, True, 2**63, 10**30, "\u0663", "007", "3\n", "\x1f3", "9" * 5000):
            with self.subTest(exp=repr(bad_exp)[:30]):
                with self.assertRaises(hand.HandError):
                    tags.split({"experiment": bad_exp})


if __name__ == "__main__":
    unittest.main()
