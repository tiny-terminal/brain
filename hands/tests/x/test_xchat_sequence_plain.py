"""A sequence id is read by its significant digits, plainly."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.x import xchat  # noqa: E402


class FakeChat:
    def decrypt_events(self, _params):
        def event(seq, text):
            return {"event": {"type": "Message", "verified": True, "id": text,
                              "sequence_id": seq, "conversation_id": "1-2",
                              "sender_id": "2", "content": {"text": text}},
                    "original_b64": ""}
        return {"events": [event("0" * 5000 + "5", "fifth"), event("3", "third"),
                           event("\u0665", "arabic five"), event("4", "fourth")]}


class XchatSequencePlainTest(unittest.TestCase):
    def test_a_padded_id_sorts_by_its_value_and_a_non_ascii_digit_does_not(self):
        session = xchat.Session("1", lambda _ids: {}, chat=FakeChat())
        got = [m["text"] for m in session.decrypt([], ["x"])]
        self.assertEqual(got, ["arabic five", "third", "fourth", "fifth"])


if __name__ == "__main__":
    unittest.main()
