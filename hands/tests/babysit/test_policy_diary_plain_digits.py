"""The diary layout is plain digits: a date in another script is no date."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.babysit import policy  # noqa: E402


class PolicyDiaryPlainDigitsTest(unittest.TestCase):
    def test_a_diary_date_in_arabic_indic_digits_is_outside_the_layout(self):
        for plain, other in (
            ("receipts/2026/12/2026-12-14.jsonl", "receipts/\u0662\u0660\u0662\u0666/\u0661\u0662/\u0662\u0660\u0662\u0666-\u0661\u0662-\u0661\u0664.jsonl"),
            ("stats/2026-12-14.json", "stats/\u0662\u0660\u0662\u0666-\u0661\u0662-\u0661\u0664.json"),
            ("accounts/2026-W50.json", "accounts/\u0662\u0660\u0662\u0666-W\u0665\u0660.json"),
            ("giveaways/drop-3.json", "giveaways/drop-\u0663.json"),
        ):
            self.assertTrue(policy.any_match(plain, policy.DIARY_LAYOUT), plain)
            self.assertFalse(policy.any_match(other, policy.DIARY_LAYOUT), other)


if __name__ == "__main__":
    unittest.main()
