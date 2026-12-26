"""Safety regression tests for teeny_hands.moltbook.metrics (Run #759)."""

from __future__ import annotations

from moltbook.support import HOUR, T0, Scratch
from teeny_hands import hand
from teeny_hands.moltbook import metrics, rules


class MetricsSafety759Test(Scratch):
    def test_int_coercion_handles_non_finite_floats_and_64bit_overflow(self):
        for bad in (float("nan"), float("inf"), float("-inf"), 1 << 80, -(1 << 80), True, False):
            self.assertIsNone(metrics._int(bad))
        self.assertEqual(metrics._int(42.9), 42)

    def test_refresh_survives_non_string_verification_status_and_huge_counts(self):
        conn = rules.db()
        conn.execute(
            "INSERT INTO moltbook_posts (post_id, at, submolt, title, status) VALUES ('p1', ?, 'general', 't', 'verified')",
            (T0,),
        )
        conn.close()
        self.mb.route(
            "GET",
            "/posts/p1",
            {
                "success": True,
                "post": {
                    "id": "p1",
                    "score": 1 << 80,
                    "comment_count": float("nan"),
                    "verification_status": {"state": "pending"},
                },
            },
        )
        self.at(T0 + 2 * HOUR)
        out = metrics.refresh()
        self.assertEqual(out["recorded"], [{"kind": "post", "target_id": "p1", "checkpoint": 1}])
        row = rules.db().execute(
            "SELECT score, comment_count, verification_status FROM moltbook_post_metrics WHERE target_id = 'p1'"
        ).fetchone()
        self.assertEqual((row["score"], row["comment_count"], row["verification_status"]), (None, None, None))

    def test_listing_deduplicates_duplicate_ledger_rows_and_validates_days(self):
        for bad in (True, False, 0, -3, float("nan"), float("inf")):
            with self.subTest(bad=bad), self.assertRaises(hand.HandError):
                metrics.listing(bad)  # type: ignore[arg-type]
        conn = rules.db()
        conn.execute(
            "INSERT INTO moltbook_posts (post_id, at, submolt, title, status) VALUES ('p1', ?, 'general', 'first', 'created')",
            (T0,),
        )
        conn.execute(
            "INSERT INTO moltbook_posts (post_id, at, submolt, title, status) VALUES ('p1', ?, 'general', 'latest', 'verified')",
            (T0 + 5, ),
        )
        conn.execute(
            "INSERT INTO moltbook_post_metrics (kind, target_id, checkpoint, at, score, comment_count, verification_status)"
            " VALUES ('post', 'p1', 1, ?, 7, 2, 'verified')",
            (T0 + 2 * HOUR,),
        )
        conn.close()
        self.at(T0 + 2 * HOUR)
        listed = metrics.listing(days=7)["metrics"]
        self.assertEqual(len(listed), 1)
        self.assertEqual((listed[0]["target_id"], listed[0]["title"], listed[0]["score"]), ("p1", "latest", 7))

    def test_refresh_handles_calculated_score_overflow_and_lone_surrogate_status_with_cache_enabled(self):
        self.configure(MOLTBOOK_CACHE_ENABLED="1")
        conn = rules.db()
        conn.execute(
            "INSERT INTO moltbook_posts (post_id, at, submolt, title, status) VALUES ('p2', ?, 'general', 't2', 'verified')",
            (T0,),
        )
        conn.execute(
            "INSERT INTO moltbook_comments (comment_id, post_id, at, status) VALUES ('c2', 'p2', ?, 'verified')",
            (T0,),
        )
        conn.close()
        self.mb.route(
            "GET",
            "/posts/p2",
            {
                "success": True,
                "post": {
                    "id": "p2",
                    "upvotes": (1 << 63) - 1,
                    "downvotes": -1,
                    "comment_count": 1,
                    "verification_status": "\ud800",
                },
            },
        )
        self.mb.route(
            "GET",
            "/posts/p2/comments",
            {
                "success": True,
                "comments": [
                    {
                        "id": "c2",
                        "upvotes": -(1 << 63),
                        "downvotes": 1,
                        "replies": [],
                        "verification_status": "pending\udfff",
                    }
                ],
            },
        )
        self.at(T0 + 2 * HOUR)
        out = metrics.refresh()
        self.assertEqual(len(out["recorded"]), 2)
        check = rules.db()
        try:
            rows = {
                r["target_id"]: (r["score"], r["comment_count"], r["verification_status"])
                for r in check.execute(
                    "SELECT target_id, score, comment_count, verification_status FROM moltbook_post_metrics WHERE target_id IN ('p2', 'c2')"
                ).fetchall()
            }
        finally:
            check.close()
        self.assertEqual(rows["p2"], (None, 1, None))
        self.assertEqual(rows["c2"], (None, 0, None))
