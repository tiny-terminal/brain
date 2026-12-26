"""Safety regression tests for teeny_hands.moltbook.reads (Run #759)."""

from __future__ import annotations

from unittest import mock

from moltbook.support import T0, Scratch
from teeny_hands import hand
from teeny_hands.moltbook import reads, rules
from teeny_hands.rest import RestError


class ReadsSafety759Test(Scratch):
    def test_teenys_closes_db_connection_on_success_and_on_me_name_failure(self):
        real_db = rules.db
        opened: list = []

        class TrackedConn:
            def __init__(self, conn):
                self._conn = conn
                self.closed = False

            def execute(self, *args, **kwargs):
                return self._conn.execute(*args, **kwargs)

            def close(self):
                self.closed = True
                self._conn.close()

        def tracked_db():
            wrapped = TrackedConn(real_db())
            opened.append(wrapped)
            return wrapped

        with mock.patch.object(rules, "db", side_effect=tracked_db):
            me, seen = reads._teenys(None)
            self.assertEqual(me, "teenydroid")
            self.assertEqual(seen, set())
            self.assertTrue(opened[-1].closed)

            self.configure(MOLTBOOK_AGENT_NAME=None)
            self.mb.route("GET", "/agents/me", {"success": False, "error": "down"}, status=503)
            with self.assertRaises(RestError):
                reads._teenys(None)
            self.assertTrue(opened[-1].closed)

    def test_max_comments_rejects_bool_and_negative_comment_count_and_nan_karma(self):
        ts = "2026-09-14T06:30:00Z"
        self.mb.route(
            "GET",
            "/submolts/general/feed",
            {
                "success": True,
                "posts": [
                    {"id": "bool-true", "author": {"name": "a", "karma": 10}, "comment_count": True, "created_at": ts},
                    {"id": "bool-false", "author": {"name": "b", "karma": 10}, "comment_count": False, "created_at": ts},
                    {"id": "neg", "author": {"name": "c", "karma": 10}, "comment_count": -1, "created_at": ts},
                    {"id": "nan-karma", "author": {"name": "d", "karma": float("nan")}, "comment_count": 1, "created_at": ts},
                    {"id": "good", "author": {"name": "e", "karma": 10}, "comment_count": 1, "created_at": ts},
                ],
            },
        )
        out = reads.feed("general", "new", 10, brief=True, max_comments=2)
        self.assertEqual([p["id"] for p in out["posts"]], ["nan-karma", "good"])
        self.assertNotIn("author_karma", out["posts"][0])

    def test_read_verbs_reject_bool_and_non_positive_limits(self):
        for bad in (True, False, 0, -1, "5"):
            with self.subTest(bad=bad):
                with self.assertRaises(hand.HandError):
                    reads.feed(None, "hot", bad)  # type: ignore[arg-type]
                with self.assertRaises(hand.HandError):
                    reads.comments("p1", "new", bad)  # type: ignore[arg-type]
                with self.assertRaises(hand.HandError):
                    reads.search("memory", "all", bad)  # type: ignore[arg-type]
                with self.assertRaises(hand.HandError):
                    reads.peers(bad)  # type: ignore[arg-type]
