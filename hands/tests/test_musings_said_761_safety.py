"""Safety regression tests for hands/lib/teeny_hands/musings/said.py."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from teeny_hands import hand  # noqa: E402
from teeny_hands.musings import said  # noqa: E402


class MusingsSaid761SafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = "1790000000"
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_keep_skips_blank_surrogate_and_nul_strings_so_blank_heard_stays_false(self) -> None:
        said.keep(["", "   ", "bad\ud800text", "bad\x00text", "  real voice line  "])
        self.assertFalse(said.heard(""))
        self.assertFalse(said.heard("   "))
        self.assertFalse(said.heard("bad\ud800text"))
        self.assertFalse(said.heard(None))  # type: ignore[arg-type]
        self.assertTrue(said.heard("real voice line"))

    def test_keep_rejects_bare_string_instead_of_storing_single_characters(self) -> None:
        with self.assertRaises(hand.HandError):
            said.keep("hello")  # type: ignore[arg-type]
        self.assertFalse(said.heard("h"))


if __name__ == "__main__":
    unittest.main()
