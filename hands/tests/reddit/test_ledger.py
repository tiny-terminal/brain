"""hands/reddit's ledger when the desk settles a task: the permalink of what
Teeny wrote, failures freeing the caps, and a settle that fails never
breaking the desk."""

from __future__ import annotations

from teeny_hands.reddit import actions, ledger, rules
from teeny_hands.tasks import queue

from .support import COMMENT, DAY, T0, THREAD, Scratch


class SettleTest(Scratch):
    def setUp(self) -> None:
        super().setUp()
        self.ready()

    def test_an_ok_write_records_its_permalink_as_teenys_own(self):
        out = actions.comment({"thread": THREAD, "body": "a comment"})
        settled = self.finish(out["task_id"], reddit={"permalink": COMMENT})
        self.assertEqual(settled["reddit"], {"rows": 1, "status": "done", "seen": 0,
                                             "permalink": "https://old.reddit.com/r/AI_Agents/comments/abc123/_/def456/"})
        [row] = self.rows()
        self.assertEqual((row["status"], row["own"]), ("done", "t1_def456"))
        self.assertIsNotNone(row["settled_at"])

    def test_a_bad_permalink_is_left_out_not_raised(self):
        out = actions.comment({"thread": THREAD, "body": "a comment"})
        settled = self.finish(out["task_id"], reddit={"permalink": "https://example.com/x"})
        self.assertEqual(settled["reddit"]["permalink_refused"], "https://example.com/x")
        self.assertEqual(self.rows()[0]["status"], "done")

    def test_a_number_it_cannot_hold_never_loses_the_permalink(self):
        own = "https://old.reddit.com/r/AI_Agents/comments/abc123/_/def456/"
        cases = (
            (float("inf"), None, None),
            (float("nan"), None, None),
            (10**400, None, None),
            (2**63, None, float(2**63)),
            (-(2**63) - 1, None, None),
            (-(2**63), -(2**63), None),
            ("--5", None, None),
            ("\u00b2", None, None),
        )
        for bad, expected_karma, expected_age in cases:
            with self.subTest(bad=str(bad)[:20]):
                conn = rules.db()
                try:
                    conn.execute("DELETE FROM reddit_actions")
                    conn.execute("DELETE FROM reddit_account")
                    conn.commit()
                finally:
                    conn.close()
                out = actions.comment({"thread": THREAD, "body": "a comment"})
                settled = self.finish(out["task_id"], reddit={
                    "permalink": COMMENT, "handle": "teeny_test", "karma": {"post": bad, "comment": "-12"}, "age_days": bad})
                self.assertEqual(settled.get("reddit", {}).get("permalink"), own)
                self.assertEqual(self.rows()[0]["own"], "t1_def456")
                conn = rules.db()
                try:
                    kept = conn.execute("SELECT karma_post, karma_comment, age_days FROM reddit_account"
                                        " WHERE handle = 'teeny_test'").fetchone()
                finally:
                    conn.close()
                self.assertEqual((kept[0], kept[1]), (expected_karma, -12))
                self.assertEqual(kept[2], expected_age)

    def test_an_age_it_keeps_still_grows_with_the_clock(self):
        def report(day: float, **said) -> float:
            self.at(T0 + day * DAY)
            ledger.settle(0, "ok", {"handle": "teenydroid", "karma": {"comment": 1}, **said})
            return rules.account()["age_days"]

        self.assertEqual(report(0, age_days=100), 100.0)
        self.assertEqual(report(3, age_days=10**400), 103.0)
        self.assertEqual(report(5), 105.0)
        # A usable age is a new reading, taken as it is.
        self.assertEqual(report(6, age_days=90), 90.0)

    def test_a_failed_task_marks_its_rows_failed(self):
        self.seen(THREAD)
        self.seen(COMMENT)
        out = actions.upvote({"targets": [THREAD, COMMENT]})
        self.finish(out["task_id"], "needs_human", "reddit said: you are doing that too much")
        self.assertEqual([r["status"] for r in self.rows()], ["failed", "failed"])
        # A failed vote may be tried again.
        actions.upvote({"targets": [THREAD]})

    def test_a_report_object_only_goes_with_a_reddit_task(self):
        from teeny_hands import hand

        tid = queue.add({"goal": "g", "start_url": "https://github.com/x", "done_when": "d"}, source="operator")["task_id"]
        queue.next_task()
        with self.assertRaises(hand.HandError):
            queue.done({"task_id": tid, "outcome": "ok", "notes": "n", "reddit": {"permalink": COMMENT}})

    def test_a_settle_that_fails_never_breaks_the_desk(self):
        out = actions.comment({"thread": THREAD, "body": "a comment"})

        def broken(*_a, **_k):
            raise RuntimeError("the ledger is gone")

        real = queue._reddit_settle
        queue._reddit_settle = broken
        self.addCleanup(setattr, queue, "_reddit_settle", real)
        settled = self.finish(out["task_id"], reddit={"permalink": COMMENT})
        self.assertEqual(settled["status"], "ok")
        self.assertNotIn("reddit", settled)
        # The row is closed from the task's own status on the next look.
        conn = __import__("teeny_hands.reddit.rules", fromlist=["db"]).db()
        try:
            self.assertEqual(ledger.sync(conn), 1)
        finally:
            conn.close()
        self.assertEqual(self.rows()[0]["status"], "done")
