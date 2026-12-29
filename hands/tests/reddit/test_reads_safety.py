"""Safety and boundary tests for teeny_hands.reddit.reads."""

from __future__ import annotations

import json
import unittest

from teeny_hands import hand
from teeny_hands.reddit import reads, rules

from .support import T0, THREAD, Scratch


class RedditReadsSafetyTest(Scratch):
    def test_feed_and_seen_reject_bool_negative_or_non_int_limits_and_cap_huge_ints(self) -> None:
        self.seen(THREAD)
        for idx, bad in enumerate((True, False, -1, -20, 2.5, "10", None)):
            with self.subTest(idx=idx):
                with self.assertRaises(hand.HandError):
                    reads.feed(limit=bad)  # type: ignore[arg-type]
                with self.assertRaises(hand.HandError):
                    reads.seen(limit=bad)  # type: ignore[arg-type]

        # Zero returns empty without hitting negative-LIMIT SQLite quirks; huge int > 2**63-1 does not raise OverflowError.
        self.assertEqual(reads.feed(limit=0)["items"], [])
        self.assertEqual(reads.seen(limit=0)["seen"], [])
        self.assertEqual(len(reads.feed(limit=10**400)["items"]), 1)
        self.assertEqual(len(reads.seen(limit=10**400)["seen"]), 1)

        # Falsy non-string subreddit arguments (0, False) are rejected rather than silently treated as None.
        for bad_sub in (0, False, 123, ["AI_Agents"]):
            with self.subTest(bad_sub=repr(bad_sub)):
                with self.assertRaises(hand.HandError):
                    reads.feed(sub=bad_sub)  # type: ignore[arg-type]

    def test_feed_is_not_starved_by_newer_comment_rows_in_reddit_seen(self) -> None:
        self.seen(THREAD)
        conn = rules.db()
        for i in range(30):
            conn.execute(
                "INSERT INTO reddit_seen (target, permalink, subreddit, title, author, task_id, seen_at)"
                " VALUES (?, ?, 'AI_Agents', 'reply', 'someone', 0, ?)",
                (f"t1_cmt{i:03d}", f"https://old.reddit.com/r/AI_Agents/comments/abc123/_/cmt{i:03d}/", T0 + 10 + i),
            )
        conn.commit()
        conn.close()
        # With limit=2, the old limit*4=8 post-fetch filter returned [] because all 8 newest rows were t1_ comments.
        items = reads.feed("AI_Agents", limit=2)["items"]
        self.assertEqual([item["target"] for item in items], ["t3_abc123"])

    def test_browse_validates_inbox_flag_and_rejects_conflicting_fields(self) -> None:
        self.account()
        for bad_body in (
            {"inbox": "false"},
            {"inbox": 1},
            {"inbox": "yes"},
            {"inbox": True, "subreddit": "AI_Agents"},
            {"inbox": True, "sort": "new"},
        ):
            with self.subTest(bad_body=bad_body):
                with self.assertRaises(hand.HandError):
                    reads.browse(bad_body)
        self.assertEqual(self.tasks(), [])

    def test_due_and_reads_handle_corrupt_timestamps_and_scrub_returned_strings(self) -> None:
        conn = rules.db()
        conn.execute(
            "INSERT INTO reddit_actions (verb, target, subreddit, status, created_at)"
            " VALUES ('browse', 'r/ai_agents', 'AI_Agents', 'done', 'not-a-number')"
        )
        conn.execute(
            "INSERT INTO reddit_seen (target, permalink, subreddit, title, author, task_id, seen_at)"
            " VALUES ('t3_clean1', 'https://old.reddit.com/r/AI_Agents/comments/clean1/', 'AI_Agents', ?, ?, 0, ?)",
            ("bad\x00title", "user\x00one", T0),
        )
        conn.commit()
        conn.close()

        due_out = reads.due()
        self.assertEqual(due_out, {"due": {"subreddit": "AI_Agents"}})
        feed_out = reads.feed("AI_Agents")
        self.assertNotIn("\x00", feed_out["items"][0]["title"])
        self.assertNotIn("\x00", feed_out["items"][0]["author"])
        json.dumps(feed_out).encode("utf-8")


if __name__ == "__main__":
    unittest.main()
