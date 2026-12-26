"""Safety regressions for guard/style.py: lone UTF-16 surrogates in
post_length/apply_house_style, bare or padded replying_to handles, non-finite
X_MAX_POST_LENGTH values, and negative max_emoji caps."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from . import support  # noqa: F401
from teeny_hands import hand
from teeny_hands.guard.style import (
    X_LONG_POST_LIMIT,
    apply_house_style,
    post_length,
    truncate_at_boundary,
    x_max_length,
)


class StyleSafetyTest(unittest.TestCase):
    def test_post_length_and_house_style_handle_lone_surrogates_without_crashing(self):
        self.assertEqual(post_length("gm \ud800"), 4)
        res = apply_house_style("gm \ud800 world", max_length=4)
        self.assertEqual(res.text, "gm")
        self.assertEqual(truncate_at_boundary("hello \ud800 world", 7), "hello")

    def test_bare_or_whitespace_replying_to_never_unlinks_other_mentions(self):
        res = apply_house_style("say hi to @someoneelse for me", replying_to="@", strip_handles=False)
        self.assertEqual(res.text, "say hi to @someoneelse for me")
        self.assertNotIn("unlinked a repeated @handle X already tags", res.fixes)

        padded = apply_house_style("heyyy @Alice welcome back", replying_to="  @alice  ")
        self.assertEqual(padded.text, "heyyy Alice welcome back")
        self.assertIn("unlinked a repeated @handle X already tags", padded.fixes)

    def test_x_max_length_matches_posting_rules_across_non_finite_and_clamped_values(self):
        from teeny_hands.guard.style import MAX_POST_LENGTH
        from teeny_hands.x import posting_rules

        saved = dict(os.environ)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "secrets").mkdir()
            os.environ["TEENY_ROOT"] = str(root)
            try:
                expected = {
                    "-inf": MAX_POST_LENGTH,
                    "inf": X_LONG_POST_LIMIT,
                    "nan": X_LONG_POST_LIMIT,
                    "100": MAX_POST_LENGTH,
                    "50000": X_LONG_POST_LIMIT,
                    "1200": 1200,
                }
                for raw, want in expected.items():
                    (root / "secrets" / "teeny.env").write_text(f"X_MAX_POST_LENGTH={raw}\n")
                    hand._ENV_CACHE = None
                    self.assertEqual(x_max_length(), want, raw)
                    self.assertEqual(x_max_length(), posting_rules.max_post_length(), raw)
            finally:
                os.environ.clear()
                os.environ.update(saved)
                hand._ENV_CACHE = None

    def test_negative_max_emoji_does_not_report_phantom_cuts(self):
        clean = apply_house_style("plain words only", max_emoji=-2)
        self.assertEqual(clean.text, "plain words only")
        self.assertEqual(clean.fixes, [])

        with_one = apply_house_style("gm 👀", max_emoji=-2)
        self.assertEqual(with_one.text, "gm")
        self.assertIn("cut 1 emoji over the cap of 0", with_one.fixes)


if __name__ == "__main__":
    unittest.main()
