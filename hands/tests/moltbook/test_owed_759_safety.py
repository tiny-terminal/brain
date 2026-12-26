"""Safety tests for teeny_hands.moltbook.owed: DB connection closing, max_items bounds, UTC naive epochs, and corrupt stimuli payloads."""

from __future__ import annotations

from unittest import mock

from .support import MINUTE, T0, Scratch
from teeny_hands import hand, stimuli
from teeny_hands.moltbook import owed, rules


class OwedSafety759Test(Scratch):
    def test_epoch_treats_naive_iso_as_utc_instead_of_local_timezone(self) -> None:
        self.assertEqual(owed.epoch("2026-09-14T06:30:00Z"), owed.epoch("2026-09-14T06:30:00"))
        self.assertIsNone(owed.epoch(""))
        self.assertIsNone(owed.epoch(123))

    def test_unanswered_rejects_boolean_or_negative_max_items_and_closes_db(self) -> None:
        for bad in (True, False, -1, "10"):
            with self.assertRaises(hand.HandError, msg=repr(bad)):
                owed.unanswered(bad)  # type: ignore[arg-type]

        real_db = rules.db
        opened = []

        class WrappedConn:
            def __init__(self, conn):
                self._conn = conn
                self.closed = False

            def close(self):
                self.closed = True
                return self._conn.close()

            def __getattr__(self, name):
                return getattr(self._conn, name)

        def tracked_db():
            w = WrappedConn(real_db())
            opened.append(w)
            return w

        with mock.patch.object(rules, "db", side_effect=tracked_db):
            self.assertEqual(owed.unanswered(0)["comments"], [])
            with self.assertRaises(hand.Refused):
                owed.decline({"comment_id": "missing", "reason": "spam"})
        self.assertEqual(len(opened), 2)
        self.assertTrue(all(c.closed for c in opened))

    def test_offer_again_recovers_from_corrupt_or_non_dict_stimulus_payload(self) -> None:
        conn = rules.db()
        inbox_conn = stimuli.db()
        try:
            self.at(T0 - 20 * MINUTE)
            owed.track(conn, "c1", "p1", None, "alice", 1, T0 - 20 * MINUTE)
            owed.offered(conn, "c1")
            stimuli.add("moltbook", "comment", "c1", "hello", who="alice")
            got = stimuli.take()
            stimuli.settle(got["tick"])
            with hand.transaction(inbox_conn):
                inbox_conn.execute("UPDATE stimuli SET payload = 'not-json' WHERE id = 'moltbook:comment:c1'")
            self.at(T0)
            self.assertTrue(owed.offer_again(conn, inbox_conn, "c1"))
        finally:
            conn.close()
            inbox_conn.close()
