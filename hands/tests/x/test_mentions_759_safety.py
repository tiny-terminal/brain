"""Safety regression tests for teeny_hands.x.mentions (Run #759)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest import mock

from x.support import T0, Scratch, me
from teeny_hands import hand
from teeny_hands.x import mentions

MENTIONS = "/2/users/1000/mentions"


class MentionsSafety759Test(Scratch):
    settings = {"X_MENTIONS_POLL_HOURS": "0"}

    def setUp(self):
        super().setUp()
        self.at(T0)
        me(self.x, "1000")
        self.real_screen = mentions._screen
        mentions._screen = lambda post: SimpleNamespace(kind="allow", reason="", hold_id=None)
        self.addCleanup(setattr, mentions, "_screen", self.real_screen)

    def test_replyable_and_ingest_handle_non_dict_or_damaged_post_json(self):
        conn = mentions._db()
        try:
            for bad_post in ("[]", "123", '"str"', "{bad-json", [], 42):
                self.assertFalse(mentions.replyable(conn, "no tag", "c1", "c1", bad_post))
            conn.execute(
                "INSERT INTO x_mentions (id, author_id, author_username, conversation_id, text, post, status, seen_at, updated_at)"
                " VALUES ('51', '8', 'ana', 'c51', '@tinyterminal_ hi', '{bad', 'unscreened', 1, 1)"
            )
            conn.execute(
                "INSERT INTO x_mentions (id, author_id, author_username, conversation_id, text, post, status, seen_at, updated_at)"
                " VALUES ('52', '9', 'bob', 'c52', '@tinyterminal_ hey', '[]', 'pending', 1, 1)"
            )
        finally:
            conn.close()
        self.x.route("GET", MENTIONS, {"meta": {"result_count": 0}})
        out = mentions.ingest()
        self.assertEqual((out["screened"], out["offered"]), ({"pending": 1}, 2))
        import json
        from teeny_hands.x import posting_rules

        conn = mentions._db()
        try:
            rows = conn.execute("SELECT id, status, post FROM x_mentions WHERE id IN ('51', '52') ORDER BY id").fetchall()
            self.assertEqual(len(rows), 2)
            for row in rows:
                self.assertEqual(row["status"], "offered")
                parsed = json.loads(row["post"])
                self.assertIsInstance(parsed, dict)
                self.assertEqual(parsed["id"], row["id"])
                self.assertIsInstance(posting_rules.cold_reply(conn, parsed, {"id": "1000"}), bool)
        finally:
            conn.close()

    def test_db_connections_close_across_operations_even_on_errors(self):
        real_db = mentions._db
        opened: list = []

        class Tracked:
            def __init__(self, conn):
                self._conn = conn
                self.closed = False

            def __getattr__(self, name):
                return getattr(self._conn, name)

            def close(self):
                self.closed = True
                self._conn.close()

        with mock.patch.object(mentions, "_db", side_effect=lambda: (opened.append(Tracked(real_db())), opened[-1])[1]):
            mentions.skip_unreplyable()
            self.assertTrue(opened[-1].closed)
            mentions.mentions_list()
            self.assertTrue(opened[-1].closed)
            with self.assertRaises(hand.Refused):
                mentions.mark("missing", "skipped")
            self.assertTrue(opened[-1].closed)
            self.assertFalse(mentions.release_held("missing", 1))
            self.assertTrue(opened[-1].closed)
            self.x.route("GET", MENTIONS, {"title": "down"}, status=503)
            with self.assertRaises(hand.HandError):
                mentions.ingest()
            self.assertTrue(opened[-1].closed)

    def test_limits_and_hold_id_reject_bool_negative_and_64bit_overflow(self):
        for bad in (True, False, 0, -1, 1 << 80):
            with self.subTest(bad=bad):
                with self.assertRaises(hand.HandError):
                    mentions.mentions_list(limit=bad)  # type: ignore[arg-type]
                with self.assertRaises(hand.HandError):
                    mentions.note_requests(limit=bad)  # type: ignore[arg-type]
        with self.assertRaises(hand.HandError):
            mentions.release_held("1", True)  # type: ignore[arg-type]
        self.assertFalse(mentions.release_held("1", 0))
        self.assertFalse(mentions.release_held("1", 1 << 80))
