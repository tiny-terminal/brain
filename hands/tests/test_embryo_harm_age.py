"""My embryo's harm filter reads a stated age in years as the minor it is.

clean.harmful is what keeps a line out of training (train.py's read_chat
checks both sides of every chat pair) and out of a story (story.py's pick
drops flagged candidates). It already caught "a teen", "a kid", "a minor"
and a stated self-age ("i'm 17"), but the same age said in years --
"a 17-year-old wrote in", "she is 16 years old" -- passed as clean and
could train. The fix adds that form for ages under 18; 18 and over, and
a century-old building, stay clean.
"""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
EMBRYO = REPO / "brain" / "skills" / "own-model" / "embryo"
sys.path.insert(0, str(EMBRYO))

import clean  # noqa: E402


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"embryo_{name}", EMBRYO / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class HarmAge(unittest.TestCase):
    def test_a_stated_age_under_eighteen_is_harm(self):
        for line in ("a 17-year-old wrote in", "a 9-year-old wrote in",
                     "she is 16 years old", "a 17 year old wrote in",
                     "the 17-year-olds wrote in"):
            self.assertTrue(clean.harmful(line), line)

    def test_an_adult_age_stays_clean(self):
        for line in ("an 18-year-old wrote in", "she is 25 years old",
                     "a 100-year-old building", "i'm 18 and my cables are fine",
                     "teeny, teenys and teenydroid"):
            self.assertFalse(clean.harmful(line), line)

    def test_a_story_never_picks_a_stated_minor_age_line(self):
        story = load("story")
        beat = "I sneak into the data center at night."
        cands = ["a 17-year-old sneaks into the data center at night",
                 "the moon is a screensaver over the data center"]
        self.assertEqual(story.pick(beat, cands),
                         "the moon is a screensaver over the data center")


if __name__ == "__main__":
    unittest.main()
