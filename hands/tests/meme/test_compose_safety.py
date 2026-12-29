"""Safety tests for the meme compositor (meme/compose.py)."""

from __future__ import annotations

from .support import Scratch
from pillow_support import needs_pillow
from teeny_hands.meme import compose


@needs_pillow
class ComposeSafetyTest(Scratch):
    def img(self, size=(800, 600)):
        from PIL import Image

        return Image.new("RGB", size, (40, 90, 160))

    def test_comic_rejects_invalid_panel_counts_mismatched_captions_and_bad_options(self):
        one = self.img()
        # 0 panels previously caused ZeroDivisionError in _cells("row", 0)
        for imgs in ([], [one], [one] * 5):
            with self.subTest(count=len(imgs)), self.assertRaises(compose.Unfit):
                compose.comic(imgs, [None] * len(imgs), "row", "under")
        # Mismatched captions length previously caused IndexError on blocks[index]
        with self.assertRaises(compose.Unfit):
            compose.comic([one, one, one], ["only one"], "row", "under")
        with self.assertRaises(compose.Unfit):
            compose.comic([one, one], ["a", "b", "extra"], "row", "under")
        with self.assertRaises(compose.Unfit):
            compose.comic([one, one], ["a", "b"], "diagonal", "under")
        with self.assertRaises(compose.Unfit):
            compose.comic([one, one], ["a", "b"], "row", "sideways")

    def test_caption_rejects_unknown_style_and_handles_whitespace_only_slots(self):
        pic = self.img()
        with self.assertRaises(compose.Unfit):
            compose.caption(pic, "hello", None, "unknown-style")
        with self.assertRaises(compose.Unfit):
            compose.caption(pic, 123, None, "impact")  # type: ignore[arg-type]
        # Whitespace-only top slot alongside real bottom text is treated as blank rather than raising "word too long"
        result, blocks = compose.caption(pic, "   \n\t  ", "real words", "impact")
        self.assertEqual(result.size, (800, 600))
        self.assertEqual([b["where"] for b in blocks], ["bottom"])

    def test_fit_block_rejects_blank_boolean_non_finite_and_huge_overflow_dimensions(self):
        spec = compose.SPECS["impact"]
        with self.assertRaises(compose.Unfit):
            compose.fit_block("   ", spec, 700, 200, 800)
        for bad in (True, False, 0, -10, float("nan"), float("inf"), float("-inf"), 1e310, -1e310):
            with self.subTest(bad=bad):
                with self.assertRaises(compose.Unfit):
                    compose.fit_block("hello", spec, bad, 200, 800)  # type: ignore[arg-type]
                with self.assertRaises(compose.Unfit):
                    compose.fit_block("hello", spec, 700, bad, 800)  # type: ignore[arg-type]
                with self.assertRaises(compose.Unfit):
                    compose.fit_block("hello", spec, 700, 200, bad)  # type: ignore[arg-type]
        with self.assertRaises(compose.Unfit):
            compose.fit_block("hello", spec, 700, 200, 800, largest=True)  # type: ignore[arg-type]

    def test_missing_glyphs_catches_lone_surrogates_and_control_characters(self):
        missing = compose.missing_glyphs("hi \ud800\udfff\x00!", compose.IMPACT_FONT)
        self.assertEqual(missing, ["\ud800", "\udfff", "\x00"])
        with self.assertRaises(compose.Unfit):
            compose.caption(self.img(), "hello \ud800", None, "impact")

    def test_prepare_refuses_extreme_aspect_ratio_that_scales_short_side_below_floor(self):
        # 6000x200 has min(size)==200, but scaling 6000 -> 2048 shrinks height to 68px (< 200px)
        ribbon = self.img((6000, 200))
        with self.assertRaises(compose.Unfit):
            compose.prepare(ribbon)
