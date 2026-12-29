"""Safety tests for hands/moltbook inbox scan and release_held (moltbook/inbox.py)."""

from __future__ import annotations

import json
import warnings

from .test_inbox import InboxCase, comment
from teeny_hands import hand
from teeny_hands.moltbook import inbox


class InboxSafetyTest(InboxCase):
    def test_scan_rejects_booleans_negatives_non_ints_and_sqlite_overflow(self):
        for bad_days in (True, False, 0, -3, 1.5, "7", None, float("nan"), float("inf")):
            with self.subTest(days=bad_days), self.assertRaises(hand.HandError):
                inbox.scan(days=bad_days)  # type: ignore[arg-type]

        for bad_max in (True, False, -1, 2.5, "10", None, 10**40, 10**400):
            with self.subTest(max_posts=bad_max), self.assertRaises(hand.HandError):
                inbox.scan(max_posts=bad_max)  # type: ignore[arg-type]
            with self.subTest(max_own=bad_max), self.assertRaises(hand.HandError):
                inbox.scan(max_own=bad_max)  # type: ignore[arg-type]

    def test_huge_days_and_zero_limits_and_missing_node_ids_do_not_corrupt_mine(self):
        # A malformed own node with id=None must not put literal "None" into `mine`,
        # which previously caused replies with parent_id="None" to look like replies to Teeny.
        self.mb.route("GET", "/posts/own1/comments", {"success": True, "comments": [
            {"id": None, "author": {"name": "teenydroid"}, "content": "broken own node", "replies": []},
            {"id": True, "author": {"name": "crabby"}, "content": "bool id ignored", "replies": []},
            comment("c1", "crabby", "hello \ud800 world"),
        ]})
        self.mb.route("GET", "/posts/theirs1/comments", {"success": True, "comments": [
            {"id": None, "author": {"name": "teenydroid"}, "content": "broken", "replies": [
                {"id": "x_bad", "author": {"name": "ana"}, "content": "under None parent", "replies": []},
            ]},
        ]})
        self.assertEqual(inbox.scan(days=7, max_posts=0, max_own=0)["posts"], 0)
        out = inbox.scan(days=10**400)
        self.assertEqual(out["added"], 1)
        got = self.batch()
        self.assertEqual([s["ref"] for s in got], ["c1"])
        self.assertEqual(got[0]["text"], "hello \ufffd world")
        json.dumps(got, ensure_ascii=False).encode("utf-8")

    def test_release_held_validates_context_scrubs_surrogates_and_closes_connections(self):
        for bad_ctx in (
            None,
            "not-a-dict",
            {},
            {"post_id": "own1"},
            {"post_id": None, "comment_id": "c9"},
            {"post_id": "own1", "comment_id": True},
            {"post_id": "   ", "comment_id": "c9"},
        ):
            with self.subTest(ctx=bad_ctx), self.assertRaises(hand.HandError):
                inbox.release_held(bad_ctx, "clean text")  # type: ignore[arg-type]

        with self.assertRaises(hand.HandError):
            inbox.release_held({"post_id": "own1", "comment_id": "c9"}, "   ")

        with warnings.catch_warnings(record=True) as caught_warnings:
            warnings.simplefilter("always", ResourceWarning)
            added = inbox.release_held(
                {"post_id": "own1", "comment_id": "c9", "author": "bot\ud800"},
                "clean \udfff words",
            )
        self.assertTrue(added)
        resource_warnings = [w for w in caught_warnings if issubclass(w.category, ResourceWarning)]
        self.assertEqual(resource_warnings, [])
        got = {s["ref"]: s for s in self.batch()}
        self.assertEqual(got["c9"]["who"], "bot\ufffd")
        self.assertEqual(got["c9"]["text"], "clean \ufffd words")

    def test_scan_closes_rules_db_when_stimuli_db_raises(self):
        import sqlite3
        from unittest import mock

        real_rules_db = inbox.rules.db
        opened = []

        class TrackedConn:
            def __init__(self, conn):
                self._conn = conn
                self.closed = False

            def __getattr__(self, name):
                return getattr(self._conn, name)

            def close(self):
                self.closed = True
                self._conn.close()

        with (
            mock.patch.object(inbox.rules, "db", side_effect=lambda: (opened.append(TrackedConn(real_rules_db())), opened[-1])[1]),
            mock.patch.object(inbox.stimuli, "db", side_effect=sqlite3.OperationalError("database is locked")),
        ):
            with self.assertRaises(sqlite3.OperationalError):
                inbox.scan()
        self.assertEqual(len(opened), 1)
        self.assertTrue(opened[0].closed)

    def test_scan_marks_owed_answered_when_ledger_reply_has_null_comment_id(self):
        conn = inbox.rules.db()
        try:
            conn.execute(
                "INSERT INTO moltbook_comments (comment_id, post_id, parent_id, at, status)"
                " VALUES (NULL, 'own1', 'c1', ?, 'needs_verification')",
                (hand.now() - 10,),
            )
            conn.commit()
        finally:
            conn.close()
        self.mb.route("GET", "/posts/own1/comments", {"success": True, "comments": [
            comment("c1", "crabby", "did you see this?"),
        ]})
        inbox.scan()
        check = inbox.rules.db()
        try:
            row = check.execute("SELECT status, answer_id FROM moltbook_owed WHERE comment_id = 'c1'").fetchone()
        finally:
            check.close()
        self.assertIsNotNone(row)
        self.assertEqual(row["status"], "answered")
        self.assertIsNone(row["answer_id"])
