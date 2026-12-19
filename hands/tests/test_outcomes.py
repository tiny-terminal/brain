"""bin/lib/outcomes.py: how an intent ended, in words for my journal."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import outcomes  # noqa: E402


class TargetTest(unittest.TestCase):
    def test_a_github_comment_names_its_repo_and_number(self):
        entry = {"do": "comment_gh", "intent": {"repo": "tiny-terminal/brain", "number": 1345}}
        self.assertEqual(outcomes.target(entry), "tiny-terminal/brain#1345")

    def test_a_github_comment_without_a_number_names_only_the_repo(self):
        # No number was named, so my journal must not invent one:
        # "tiny-terminal/brain#None" reads as a real issue that is not.
        for intent in ({"repo": "tiny-terminal/brain"},
                       {"repo": "tiny-terminal/brain", "number": None},
                       {"repo": "tiny-terminal/brain", "number": ""}):
            with self.subTest(intent=intent):
                self.assertEqual(
                    outcomes.target({"do": "comment_gh", "intent": intent}),
                    "tiny-terminal/brain")

    def test_number_zero_is_still_named(self):
        entry = {"do": "comment_gh", "intent": {"repo": "tiny-terminal/brain", "number": 0}}
        self.assertEqual(outcomes.target(entry), "tiny-terminal/brain#0")


if __name__ == "__main__":
    unittest.main()
