"""A one-to-one DM conversation id names its participant in plain digits."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.x import dms  # noqa: E402


class ParticipantPlainDigitsTest(unittest.TestCase):
    def test_an_ordinary_direct_conversation_names_the_other_person(self):
        self.assertEqual(dms._participant("200-100", "100"), "200")
        self.assertEqual(dms._participant("100-200", "100"), "200")

    def test_a_participant_that_is_not_plain_digits_is_no_participant(self):
        # "²".isdigit() and "٢٠٠".isdigit() are both True, but neither is an
        # X user id: reading one as the participant stores a conversation
        # under an id nobody has instead of skipping it like a group.
        for bad in ("²-100", "٢٠٠-100", "2" * 20 + "-100", "g200-100", "200", "100-100"):
            self.assertIsNone(dms._participant(bad, "100"), bad)


if __name__ == "__main__":
    unittest.main()
