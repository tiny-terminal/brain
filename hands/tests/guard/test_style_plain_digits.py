"""X_MAX_POST_LENGTH is plain digits only; anything else keeps the default."""

from __future__ import annotations

import unittest
from unittest import mock

from . import support  # noqa: F401  (puts hands/lib on the path)
from teeny_hands.guard import style


class XMaxLengthTest(unittest.TestCase):
    def test_a_numeric_setting_is_plain_digits_only(self):
        cases = (("280", 280), ("10", style.MAX_POST_LENGTH), ("99999", style.X_LONG_POST_LIMIT),
                 ("inf", style.X_LONG_POST_LIMIT), ("1e2", style.X_LONG_POST_LIMIT),
                 ("280.9", style.X_LONG_POST_LIMIT), ("1_000", style.X_LONG_POST_LIMIT),
                 ("+280", style.X_LONG_POST_LIMIT), ("lots", style.X_LONG_POST_LIMIT),
                 (None, style.X_LONG_POST_LIMIT))
        for raw, want in cases:
            with mock.patch("teeny_hands.hand.setting", return_value=raw):
                self.assertEqual(style.x_max_length(), want, raw)
