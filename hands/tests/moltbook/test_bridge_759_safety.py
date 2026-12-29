"""Safety regression tests for teeny_hands.moltbook.bridge (Run #759)."""

from __future__ import annotations

from moltbook.support import HOUR, Scratch
from teeny_hands import hand, requests as build_requests, stimuli
from teeny_hands.moltbook import bridge

OWN = "11111111-1111-4111-8111-111111111111"
THEIRS = "22222222-2222-4222-8222-222222222222"
LONG = "a substantive comment well over eighty characters about keeping append-only ledgers consistent across retries"
PAIN = {
    "ask": "a tiny cli that checks a stored Moltbook id is a whole UUID before an agent fires at it",
    "voiced": [{"post_id": OWN, "comment_id": THEIRS, "agent": "franassistant"}],
}


class BridgeSafety759Test(Scratch):
    def test_highlight_rejects_invalid_hours(self):
        for bad in (True, False, 0, -5, float("nan"), float("inf"), "24"):
            with self.subTest(bad=bad), self.assertRaises(hand.HandError):
                bridge.highlight(bad)  # type: ignore[arg-type]

    def test_highlight_skips_malformed_or_traversal_post_ids_in_stimuli(self):
        now = hand.now()
        for idx, bad_pid in enumerate(("../agents/me", True, {"id": OWN}, ["x"], "bad/id")):
            stimuli.add(
                "moltbook",
                "comment",
                f"bad-{idx}",
                LONG,
                who="ana",
                payload={"post_id": bad_pid},
                at=now - HOUR,
            )
        out = bridge.highlight()
        self.assertIsNone(out["highlight"])
        self.assertEqual(self.mb.requests("GET"), [])

    def test_voiced_rejects_bool_and_handles_out_of_range_sqlite_ints(self):
        out = bridge.helpdesk({"pain": PAIN})
        rid = out["filed"]["request_id"]
        self.assertEqual(len(bridge.voiced(rid)), 1)
        for bad in (True, False, "1"):
            with self.subTest(bad=bad), self.assertRaises(hand.HandError):
                bridge.voiced(bad)  # type: ignore[arg-type]
        self.assertEqual(bridge.voiced(0), [])
        self.assertEqual(bridge.voiced(-7), [])
        self.assertEqual(bridge.voiced(1 << 80), [])

    def test_helpdesk_rejects_dangling_comment_fields_before_filing_pain(self):
        for bad in (
            {"post_id": THEIRS, "pain": PAIN},
            {"post_id": THEIRS, "body": "", "pain": PAIN},
            {"parent_id": OWN, "pain": PAIN},
        ):
            with self.subTest(bad=bad), self.assertRaises(hand.HandError):
                bridge.helpdesk(bad)
        self.assertEqual(build_requests.listing()["requests"], [])
