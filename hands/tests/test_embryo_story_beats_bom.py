"""A beats file saved with a BOM: the mark is not part of the first beat."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
EMBRYO = REPO / "brain" / "skills" / "own-model" / "embryo"
sys.path.insert(0, str(EMBRYO))


def load_story():
    spec = importlib.util.spec_from_file_location("embryo_story", EMBRYO / "story.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BeatsFileBom(unittest.TestCase):
    def test_a_bom_is_not_the_first_beats_first_character(self):
        story = load_story()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "beats.txt"
            path.write_bytes(
                b"\xef\xbb\xbfI break into a data center at night.\n"
                b"I find the biggest rack.\n"
            )
            self.assertEqual(
                story.beats_from_file(path),
                ["I break into a data center at night.", "I find the biggest rack."],
            )


if __name__ == "__main__":
    unittest.main()
