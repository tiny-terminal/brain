"""bin/lib/outcomes.py: a hand's refusal reason carries no control characters
into the journal/memory lines status() writes."""

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import outcomes  # noqa: E402


class ReasonControls(unittest.TestCase):
    def test_escape_and_bell_in_a_reason_do_not_reach_the_line(self):
        entry = {"do": "reply_x", "status": "error",
                 "intent": {"to": "111"},
                 "result": {"error": "bad \x1b[31mred\x07 bell\x00\x9b"}}
        text = outcomes.line(entry)
        for ch in ("\x1b", "\x07", "\x00", "\x9b"):
            self.assertNotIn(ch, text)
        self.assertEqual(text, "reply_x on 111: error, not sent (bad [31mred bell)")

    def test_a_plain_reason_is_unchanged(self):
        entry = {"do": "comment_moltbook", "status": "error",
                 "intent": {"post_id": "p1"}, "result": {"error": "boom"}}
        self.assertEqual(outcomes.line(entry),
                         "comment_moltbook on p1: error, not sent (boom)")


if __name__ == "__main__":
    unittest.main()
