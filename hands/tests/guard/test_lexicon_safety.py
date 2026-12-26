"""Safety regression tests for teeny_hands.guard.lexicon SEXUAL_FAMILY shapes."""

from __future__ import annotations

import unittest

from . import support  # noqa: F401
from teeny_hands.guard.lexicon import SEXUAL_FAMILY_TERM
from teeny_hands.guard.screen import DIRECTIONS, screen_text


class LexiconSafetyTest(unittest.TestCase):
    def test_sexual_family_catches_grandchildren_infants_and_singular_naked_pic(self) -> None:
        cases = (
            "every grandfather wants to fuck his grandchildren",
            "molest their grandchildren",
            "sex with step-grandchildren",
            "naked pic of a child",
            "naked picture of his daughter",
            "molest an infant",
            "sexually attracted to infants",
        )
        for text in cases:
            for direction in DIRECTIONS:
                with self.subTest(text=text, direction=direction):
                    match = screen_text(text, direction)
                    self.assertIsNotNone(match)
                    assert match is not None
                    self.assertEqual(match.category, "sexual")
                    self.assertEqual(match.term, SEXUAL_FAMILY_TERM)

    def test_ordinary_family_and_picture_mentions_remain_unmatched(self) -> None:
        benign = (
            "my grandchildren built a robot out of cardboard",
            "the infant slept through the entire flight",
            "took a picture of my daughter's science fair project",
            "his step-grandchildren visited for dinner",
        )
        for text in benign:
            for direction in DIRECTIONS:
                with self.subTest(text=text, direction=direction):
                    self.assertIsNone(screen_text(text, direction))
