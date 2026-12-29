"""Safety regression tests for teeny_hands.moltbook.rules (Run #759)."""

from __future__ import annotations

from moltbook.support import Scratch
from teeny_hands import hand
from teeny_hands.moltbook import rules


class RulesSafety759Test(Scratch):
    def test_claimed_at_rejects_nan_inf_and_negative_epochs_instead_of_failing_open(self):
        conn = rules.db()
        self.addCleanup(conn.close)
        for bad in ("nan", "NaN", "inf", "-inf", "-10"):
            self.configure(MOLTBOOK_CLAIMED_AT=bad)
            with self.subTest(bad=bad), self.assertRaises(hand.HandError):
                rules.new_agent(conn)
        self.configure(MOLTBOOK_CLAIMED_AT="   ")
        self.assertTrue(rules.new_agent(conn))

    def test_corrupted_consecutive_failures_row_fails_closed_into_lockout(self):
        conn = rules.db()
        self.addCleanup(conn.close)
        conn.execute(
            "INSERT OR REPLACE INTO moltbook_state (name, value, at) VALUES ('consecutive_failures', 'corrupt', 1)"
        )
        self.assertEqual(rules.failures(conn), rules.LOCKOUT_AFTER)
        with self.assertRaises(hand.Refused) as ctx:
            rules.check_lockout(conn)
        self.assertEqual(ctx.exception.detail["rule"], "verification_lockout")

    def test_post_slot_rejects_nan_bool_and_negative_wait_without_sleeping(self):
        slept: list[float] = []
        for bad in (True, False, -1, float("nan"), float("inf")):
            with self.subTest(bad=bad), self.assertRaises(hand.HandError):
                rules.post_slot(wait=bad, sleep=slept.append)  # type: ignore[arg-type]
        self.assertEqual(slept, [])

    def test_check_collab_deduplicates_mixed_case_mentions_of_same_agent(self):
        conn = rules.db()
        self.addCleanup(conn.close)
        with self.assertRaises(hand.Refused) as ctx:
            rules.check_collab(conn, "A collab with u/Crabby alongside u/crabby")
        self.assertEqual(len(ctx.exception.detail["names"]), 1)
