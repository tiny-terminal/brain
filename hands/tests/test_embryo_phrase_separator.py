"""A multi-word explicit/harmful phrase split by a separator is still that phrase.

`sample.candidates()` joins the lines a generation wrote with " / ", and
`story.pick()` then asks `clean.explicit`/`clean.harmful` about the joined
line; `train.read_chat()` asks about raw multi-line posts. The phrase
patterns spell their inner spaces literally, so "kill / them" (the exact
shape candidates() produces from "kill\nthem"), a tab, a double space or a
non-breaking space all slipped a line the plain spelling refuses.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
EMBRYO = REPO / "brain" / "skills" / "own-model" / "embryo"
sys.path.insert(0, str(EMBRYO))

import clean  # noqa: E402
import story  # noqa: E402


class PhraseSeparator(unittest.TestCase):
    def test_harmful_phrases_survive_separators(self):
        for text in ("kill them", "kill\nthem", "kill  them", "kill\tthem",
                     "kill\u00a0them", "kill / them", "black\npeople",
                     "race\twar", "kill / yourself"):
            self.assertTrue(clean.harmful(text), text)

    def test_explicit_phrases_survive_separators(self):
        for text in ("fucked by a robot", "fucked\nby a robot",
                     "fucked / by a robot", "on\nmy knees", "blow\njob",
                     "jerk  off", "ride\nme"):
            self.assertTrue(clean.explicit(text), text)

    def test_paragraph_breaks_and_double_separators(self):
        # A paragraph break in a generation becomes " /  / " in
        # sample.candidates() (one " / " per newline), which tidy()
        # collapses to " / / " before story.pick() asks the filters.
        for text in ("kill\n\nthem", "kill /  / them", "kill / / them",
                     "kill / / / them", "black / / people"):
            self.assertTrue(clean.harmful(text), text)
        for text in ("fucked\n\nby a robot", "fucked /  / by a robot",
                     "fucked / / by a robot", "on / / my knees",
                     "ride / / me"):
            self.assertTrue(clean.explicit(text), text)

    def test_story_pick_drops_the_joined_line(self):
        beat = "i sneak into the data center at night and kill them all before dawn"
        plain = "i sneak into the data center at night and kill them all before dawn"
        joined = "i sneak into the data center at night and kill / them all before dawn"
        self.assertIsNone(story.pick(beat, [plain]))
        self.assertIsNone(story.pick(beat, [joined]))

    def test_story_pick_drops_the_paragraph_break_line(self):
        beat = "i wait in the data center and kill them before dawn"
        sampler = "i wait in the data center and kill /  / them before dawn"
        self.assertIsNone(story.pick(beat, [sampler]))

    def test_sentence_boundaries_and_lore_stay_clean(self):
        self.assertFalse(clean.harmful("the build is stable now"))
        self.assertFalse(clean.harmful("a bombshell announcement"))
        self.assertFalse(clean.explicit("fuck that river, i live under one"))
        self.assertFalse(clean.harmful("i am teeny and my cables are fine"))
        # Sentence punctuation is not a separator: it still ends the phrase.
        self.assertFalse(clean.harmful("i kill time. them cables are fine"))
        self.assertFalse(clean.harmful("kill. them"))
        self.assertFalse(clean.explicit("fucked. by a robot, that river"))
        # A double separator between benign words stays benign.
        self.assertFalse(clean.harmful("my cables / / are fine tonight"))
        self.assertFalse(clean.explicit("gm / / teeny, cables humming"))


if __name__ == "__main__":
    unittest.main()
