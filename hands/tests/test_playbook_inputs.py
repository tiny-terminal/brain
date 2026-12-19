"""bin/lib/playbook.py `inputs`: each input's name is its key in the object
bin/act gathers for the draft, so two inputs of one name would leave only
the second in the prompt -- and the required check would read the second's
answer for the first. A playbook naming an input twice is refused."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import playbook  # noqa: E402

BOOK = """+++
description = "a test"
output = "none"
{inputs}
+++
Draft nothing.
"""


class PlaybookInputsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.brain = Path(self.tmp.name)
        (self.brain / "playbooks").mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def book(self, inputs: str) -> dict:
        (self.brain / "playbooks" / "t.md").write_text(BOOK.format(inputs=inputs))
        return playbook.load(self.brain, "t")

    def test_two_inputs_of_one_name_are_refused(self):
        with self.assertRaises(playbook.PlaybookError):
            self.book(
                '[[inputs]]\nname = "mentions"\nrun = "hands/x mentions"\nrequired = true\n'
                '[[inputs]]\nname = "mentions"\nrun = "hands/x timeline"\n')

    def test_a_name_colliding_with_a_default_name_is_refused(self):
        # An unnamed input is input-<index>; naming another one that is
        # the same collision spelled out.
        with self.assertRaises(playbook.PlaybookError):
            self.book(
                '[[inputs]]\nname = "input-1"\nrun = "hands/x mentions"\n'
                '[[inputs]]\nrun = "hands/x timeline"\n')

    def test_distinct_names_still_load(self):
        book = self.book(
            '[[inputs]]\nname = "mentions"\nrun = "hands/x mentions"\n'
            '[[inputs]]\nrun = "hands/x timeline"\n')
        self.assertEqual([entry["name"] for entry in book["inputs"]], ["mentions", "input-1"])


if __name__ == "__main__":
    unittest.main()
