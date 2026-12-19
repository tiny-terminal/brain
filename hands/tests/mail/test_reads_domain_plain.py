"""A domain filter that reads as nothing refuses, it does not widen."""

from __future__ import annotations

from .support import Scratch
from teeny_hands import hand
from teeny_hands.mail import reads


class FakeApi:
    def __init__(self):
        self.calls = []

    def call(self, method, path, query=None):
        self.calls.append(path)
        if path.endswith("/messages"):
            return {"messages": [
                {"message_id": "<m1@x>", "from": "Moltbook <no-reply@moltbook.com>"},
                {"message_id": "<m2@x>", "from": "Ana <ana@example.com>"},
            ]}
        return {"message_id": "<m1@x>", "subject": "Verify", "text": "Your code is 551234"}


class ReadsDomainPlainTest(Scratch):
    def test_an_empty_domain_filter_is_refused_before_any_read(self):
        for bad in ("@", " ", " @ ", ".moltbook.com", "moltbook..com", "a@moltbook.com"):
            api = FakeApi()
            with self.assertRaises(hand.Refused, msg=bad):
                reads.recent_codes(30, bad, api)
            self.assertEqual(api.calls, [], bad)

    def test_a_plain_domain_still_filters(self):
        out = reads.recent_codes(30, "@Moltbook.com", FakeApi())
        self.assertEqual([f["message_id"] for f in out["found"]], ["<m1@x>"])
        self.assertEqual(out["from_domain"], "moltbook.com")
