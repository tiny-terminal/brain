"""Safety regressions for media/fit.py: >80 MP images exceeding twice Pillow's
MAX_PIXELS threshold, uppercase/dotted PNG extensions, and invalid byte caps."""

from __future__ import annotations

import io
import unittest

from pillow_support import needs_pillow
from teeny_hands import hand
from teeny_hands.media import fit


@needs_pillow
class FitSafetyTest(unittest.TestCase):
    def test_images_over_twice_max_pixels_still_raise_refused_pixels(self):
        from PIL import Image

        out = io.BytesIO()
        saved_cap = Image.MAX_IMAGE_PIXELS
        try:
            Image.MAX_IMAGE_PIXELS = None
            Image.new("1", (10_000, 10_000)).save(out, "PNG")
        finally:
            Image.MAX_IMAGE_PIXELS = saved_cap
        bomb = out.getvalue()

        with self.assertRaises(hand.Refused) as ctx1:
            fit.open_checked(io.BytesIO(bomb))
        self.assertEqual(ctx1.exception.detail["rule"], "pixels")

        with self.assertRaises(hand.Refused) as ctx2:
            fit.under_limit(bomb + b"\x00" * fit.X_IMAGE_MAX_BYTES, "png")
        self.assertEqual(ctx2.exception.detail["rule"], "pixels")

    def test_uppercase_or_dotted_png_extension_keeps_lossless_png(self):
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (600, 600), (20, 40, 80)).save(buf, "PNG", compress_level=0)
        uncompressed = buf.getvalue()
        limit = len(uncompressed) - 100
        self.assertGreater(limit, 5_000)

        shrunk, ext, info = fit.under_limit(uncompressed, ".PNG", limit=limit)
        self.assertEqual(ext, "png")
        self.assertLess(len(shrunk), limit)
        self.assertEqual(info["to_ext"], "png")

    def test_boolean_or_non_positive_limits_are_refused(self):
        from PIL import Image

        img = Image.new("RGB", (400, 400), (10, 20, 30))
        for bad_limit in (False, True, 0, -10):
            with self.assertRaises(hand.Refused) as ctx1:
                fit.under_limit(b"1234", "png", limit=bad_limit)  # type: ignore[arg-type]
            self.assertEqual(ctx1.exception.detail["rule"], "size")
            with self.assertRaises(hand.Refused) as ctx2:
                fit.encode(img, "png", limit=bad_limit)  # type: ignore[arg-type]
            self.assertEqual(ctx2.exception.detail["rule"], "size")


if __name__ == "__main__":
    unittest.main()
