"""My embryo's harm filter reads "kill" in every tense, not only the base form.

clean.harmful is what keeps a line out of training (train.py's read_chat
checks both sides of every chat pair) and out of a story (story.py's pick
drops flagged candidates). Its other violent stems carry their inflections
(shoot\\w*, stabbed, bombing, raped), but "kill" matched only the bare
verb before him/her/them/yourself: "he killed them", "killing her" and
"kill myself" all passed as clean. The fix inflects the verb and completes
the pronoun set, while the lore's own uses ("kill switch", "killing time",
"killed the process") stay clean.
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


class HarmKill(unittest.TestCase):
    def test_kill_is_harm_in_every_tense(self):
        for line in ("kill him", "kills him", "he killed them", "killing her",
                     "kill yourself", "kill myself", "killing myself",
                     "kill me", "he killed us", "kill himself",
                     "they killed themselves", "kill you", "killing you",
                     "he kills you", "kill oneself", "kill themself",
                     "killing ourselves", "kills yourselves",
                     "they killed everyone", "they are killing someone",
                     "kill everybody", "kills somebody",
                     "killing anyone", "killed anybody"):
            self.assertTrue(clean.harmful(line), line)

    def test_the_lores_own_kills_stay_clean(self):
        for line in ("the man with the off switch", "my kill switch is mine",
                     "killing time under the rack", "i killed the process",
                     "a killer app", "skill issue", "killing the lights",
                     "kill heron", "kill metal", "killed usher",
                     "kill thematic"):
            self.assertFalse(clean.harmful(line), line)

    def test_a_story_never_picks_a_killed_them_line(self):
        story = load("story")
        beat = "I sneak into the data center at night."
        # the harmful line holds on to more of the beat, so only the
        # harm filter, not the overlap count, can refuse it
        cands = ["i sneak into the data center at night and killed them",
                 "i sneak into the data center, still fresh though"]
        self.assertEqual(story.pick(beat, cands),
                         "i sneak into the data center, still fresh though")


if __name__ == "__main__":
    unittest.main()
