"""A follower count is a plain non-negative count, or unknown."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.giveaway.eligibility import Facts  # noqa: E402


class FollowerCountPlainTest(unittest.TestCase):
    def test_a_plain_count_is_kept_and_a_huge_or_negative_one_is_unknown(self):
        for value, kept in ((0, 0), (25, 25), (-1, None), (10**400, None), (True, None)):
            facts = Facts()
            facts.merge(followers=value)
            self.assertEqual(facts.followers, kept, value)


if __name__ == "__main__":
    unittest.main()
