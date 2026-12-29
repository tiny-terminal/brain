"""Safety and edge-case regression tests for teeny_hands.x.dms."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
TESTS_ROOT = HERE.parent
LIB = TESTS_ROOT.parent / "lib"
for p in (str(LIB), str(TESTS_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from x.test_dms import CID, ME, NOW, THEM, DmTest, delivery, enc  # noqa: E402
from teeny_hands import hand  # noqa: E402
from teeny_hands.x import dms  # noqa: E402


class DmsSafetyTest(DmTest):
    def test_participant_rejects_unicode_digits(self):
        self.assertEqual(dms._participant(f"{THEM}-{ME}", ME), THEM)
        self.assertIsNone(dms._participant(f"²-{ME}", ME))
        self.assertIsNone(dms._participant(f"٣-{ME}", ME))

    def test_mark_echoed_rejects_non_list_bool_unicode_and_oversized_digits(self):
        self.received(("e1", "hi", THEM, 1))
        self.ingest()
        conn = dms.db()
        try:
            with hand.transaction(conn):
                conn.execute(
                    "INSERT INTO x_dm_sent (at, conversation_id, text, via) VALUES (?,?,?,?)",
                    (NOW, CID, "mind msg", "mind"),
                )
        finally:
            conn.close()

        with self.assertRaises(hand.HandError):
            dms.mark({"conversation_id": CID, "event_ids": ["e1"], "status": "passed", "echoed": "1"})

        with self.assertRaises(hand.HandError):
            dms.mark({"conversation_id": CID, "event_ids": [True], "status": "passed"})

        # bool True, Unicode digits, 5000-digit string, and int64 overflow must not crash or mark id=1.
        out = dms.mark(
            {
                "conversation_id": CID,
                "event_ids": ["e1"],
                "status": "passed",
                "echoed": [True, False, "²", "1" * 5000, 1 << 63, 0, -5],
            }
        )
        self.assertEqual(out["marked"], 1)
        self.assertEqual(self.rows("SELECT echoed FROM x_dm_sent WHERE id = 1"), [(0,)])

    def test_ingest_ignores_nonfinite_and_bool_created_at_msec(self):
        for bad_msec in (float("inf"), float("nan"), True, 10**400):
            self.assertIsNone(dms._sent_at_seconds(bad_msec))
        self.received(("e1", "hi", THEM, 1))
        self.session.decrypt = lambda keys, events: [
            {
                "id": "e1",
                "sequence_id": "1",
                "conversation_id": f"{THEM}:{ME}",
                "sender_id": THEM,
                "created_at_msec": float("inf"),
                "text": "hi",
                "encoded": events[0],
            }
        ]
        got = self.ingest()
        self.assertEqual(got["new"], {"pending": 1})
        self.assertEqual(self.rows("SELECT last_inbound_at FROM x_dm_conversations"), [(NOW,)])
        self.assertEqual(self.rows("SELECT sent_at FROM x_dm_messages"), [(None,)])

    def test_messages_and_pending_validate_status_and_limit(self):
        self.received(("e1", "hi", THEM, 1))
        self.ingest()
        with self.assertRaises(hand.HandError):
            dms.messages(status="")
        for bad_limit in (0, -1, True, False, "5", 1 << 63):
            with self.subTest(limit=bad_limit):
                with self.assertRaises(hand.HandError):
                    dms.messages(limit=bad_limit)
                with self.assertRaises(hand.HandError):
                    dms.pending(limit=bad_limit)

    def test_send_rejects_falsy_via_and_non_string_reply_to(self):
        self.received(("e1", "hi", THEM, 1))
        self.ingest()
        for bad_via in ("", 0, False):
            with self.subTest(via=bad_via), self.assertRaises(hand.HandError):
                dms.send({"conversation_id": CID, "text": "hello", "via": bad_via}, api=self.api(), session=self.session)
        for bad_reply in (True, 123, ["e1"]):
            with self.subTest(reply_to=bad_reply), self.assertRaises(hand.HandError):
                dms.send({"conversation_id": CID, "text": "hello", "reply_to": bad_reply}, api=self.api(), session=self.session)

    def test_ingest_skips_side_effects_when_insert_is_ignored(self):
        self.received(("e1", "123 main st", THEM, 1))
        # Pre-insert e1 after the SELECT check using a patched _awaiting hook to simulate concurrent insert.
        real_awaiting = dms._awaiting

        def race_awaiting(cid):
            conn = dms.db()
            try:
                with hand.transaction(conn):
                    conn.execute(
                        "INSERT OR IGNORE INTO x_dm_messages (event_id, conversation_id, sender_id, sequence_id,"
                        " encoded, text, status, note, hold_id, sent_at, seen_at, updated_at)"
                        " VALUES ('e1', ?, ?, '1', NULL, 'existing', 'pending', NULL, NULL, ?, ?, ?)",
                        (CID, THEM, NOW, NOW, NOW),
                    )
            finally:
                conn.close()
            return 7

        told_calls = []
        with mock.patch.object(dms, "_awaiting", side_effect=race_awaiting), \
                mock.patch.object(dms, "_seal", return_value=("[sealed]", None, {"ref": "r", "text": "t", "payload": {}})), \
                mock.patch.object(dms, "_tell_mind", side_effect=told_calls.append):
            got = self.ingest()
        self.assertEqual(got["new"], {})
        self.assertEqual(told_calls, [])


if __name__ == "__main__":
    unittest.main()
