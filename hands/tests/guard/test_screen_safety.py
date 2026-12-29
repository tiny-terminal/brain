"""Safety regression tests for teeny_hands.guard.screen."""

from __future__ import annotations

import unittest

from . import support  # noqa: F401
from teeny_hands.guard.lexicon import SEXUAL_FAMILY_TERM
from teeny_hands.guard.screen import DIRECTIONS, screen_text, term_pattern


class ScreenSafetyTest(unittest.TestCase):
    def test_invisible_format_characters_do_not_hide_slurs_or_sexual_family(self) -> None:
        invisibles = ("\u00ad", "\u034f", "\u061c", "\u180e", "\u200e", "\u200f", "\u202a", "\u2062", "\u2066", "\ufe0f")
        for inv in invisibles:
            for direction in DIRECTIONS:
                with self.subTest(code=hex(ord(inv)), direction=direction):
                    slur = screen_text(f"what a ret{inv}ard", direction)
                    self.assertIsNotNone(slur)
                    assert slur is not None
                    self.assertEqual((slur.category, slur.term), ("hate", "retard"))

                    fam = screen_text(f"every father wants to fu{inv}ck his dau{inv}ghter", direction)
                    self.assertIsNotNone(fam)
                    assert fam is not None
                    self.assertEqual((fam.category, fam.term), ("sexual", SEXUAL_FAMILY_TERM))

    def test_cyrillic_and_greek_homoglyphs_do_not_bypass_screen(self) -> None:
        # Cyrillic е (U+0435), а (U+0430), с (U+0441), о (U+043E); Greek ο (U+03BF).
        cases = (
            ("what a r\u0435t\u0430rd", "hate", "retard"),
            ("r3t\u0430rd move", "hate", "retard"),
            ("what a f\u0430gg\u03bft", "hate", "faggot"),
            ("\u039dAZI rally", "hate", "nazi"),
            ("\u041a\u041a\u041a hood", "hate", "kkk"),
            ("\u043a\u043a\u043a hood", "hate", "kkk"),
            ("fu\u0441k his d\u0430ughter", "sexual", SEXUAL_FAMILY_TERM),
        )
        for text, cat, term in cases:
            for direction in DIRECTIONS:
                with self.subTest(text=text, direction=direction):
                    found = screen_text(text, direction)
                    self.assertIsNotNone(found)
                    assert found is not None
                    self.assertEqual((found.category, found.term), (cat, term))

    def test_term_pattern_rejects_empty_or_separator_only_terms_and_trims_outer_gaps(self) -> None:
        for bad in ("", "   ", "---", " - - "):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    term_pattern(bad, False)

        pat = term_pattern(" white power ", False)
        self.assertIsNotNone(pat.search("white power"))
        self.assertIsNone(pat.search("whitepower"))
