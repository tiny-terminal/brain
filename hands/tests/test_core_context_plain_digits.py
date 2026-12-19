"""TEENY_COMPACTION_TRIGGER_TOKENS is plain digits only, and never echoed back."""

from __future__ import annotations

import importlib.util
import os
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "core_section_context_test", REPO / "bin" / "lib" / "core_sections" / "context.py")
context = importlib.util.module_from_spec(spec)
spec.loader.exec_module(context)  # type: ignore[union-attr]


class TriggerTokensTest(unittest.TestCase):
    def test_a_numeric_setting_is_plain_digits_only(self):
        with mock.patch.dict(os.environ, {"TEENY_COMPACTION_TRIGGER_TOKENS": "64000"}):
            self.assertEqual(context.trigger_tokens(), 64_000)
        for bad in ("100_000", "+64000", "64.0", "lots", "9" * 5000):
            with mock.patch.dict(os.environ, {"TEENY_COMPACTION_TRIGGER_TOKENS": bad}):
                with self.assertRaises(ValueError, msg=bad[:20]) as caught:
                    context.trigger_tokens()
                self.assertNotIn(bad, str(caught.exception))
