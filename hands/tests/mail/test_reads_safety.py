"""Regression tests for hands/lib/teeny_hands/mail/reads.py."""

from __future__ import annotations

import unittest
from unittest import mock

from teeny_hands import hand
from teeny_hands.mail import reads


class _FakeApi:
    def __init__(self, responses):
        self._responses = responses
        self.calls = []

    def call(self, method, path, query=()):
        self.calls.append((method, path, query))
        return self._responses[path]


class MailReadsSafetyTest(unittest.TestCase):
    def test_whoami_handles_non_string_inbox_id_without_crashing(self):
        fake = _FakeApi({"/auth/me": {"inbox_id": 12345}})
        with mock.patch.object(reads.CACHE, "cached", side_effect=lambda _k, _a, fn: fn()),              mock.patch.object(reads.client, "inbox", return_value="teeny@agentmail.to"):
            got = reads.whoami(fake)  # type: ignore[arg-type]
        self.assertIsNone(got["matches"])

    def test_recent_codes_rejects_bad_since_minutes_and_from_domain_and_skips_missing_message_id(self):
        for bad_min in (True, False, 0, -5, 10**9, "10"):
            with self.subTest(since_minutes=bad_min):
                with self.assertRaises(hand.HandError):
                    reads.recent_codes(bad_min, None)  # type: ignore[arg-type]
        for bad_dom in (123, "evil@github.com", "bad..domain", "a/b.com", "bad domain", "..", ".", "@", "@.."):
            with self.subTest(from_domain=bad_dom):
                with self.assertRaises(hand.HandError):
                    reads.recent_codes(30, bad_dom)  # type: ignore[arg-type]

        # Ensure domain matching checks only the host part after '@' and skips rows missing message_id.
        fake = _FakeApi({
            "/inboxes/teeny%40agentmail.to/messages": {
                "messages": [
                    {"from": "a@sub.github.com", "message_id": None},
                    {"from": "a@notgithub.com", "message_id": "m-wrong"},
                    {"from": "verify@sub.github.com", "message_id": "m-good"},
                ]
            },
            "/inboxes/teeny%40agentmail.to/messages/m-good": {
                "message_id": "m-good",
                "from": "verify@sub.github.com",
                "subject": "Your verification code",
                "text": "Your code is 482913",
                "timestamp": "2026-12-23T21:00:00Z",
            },
        })
        with mock.patch.object(reads.client, "inbox", return_value="teeny@agentmail.to"),              mock.patch.object(hand, "now", return_value=1798059600.0):
            res = reads.recent_codes(60, "@.GitHub.com.", fake)  # type: ignore[arg-type]
        self.assertEqual(res["from_domain"], "github.com")
        self.assertEqual(len(res["found"]), 1)
        self.assertEqual(res["found"][0]["message_id"], "m-good")
        self.assertEqual(res["found"][0]["codes"], ["482913"])


if __name__ == "__main__":
    unittest.main()
