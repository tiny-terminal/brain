"""Safety tests for Moltbook challenge expiry sweep (moltbook/expiry.py)."""

from __future__ import annotations

import json

from .support import MINUTE, T0, Scratch
from .test_expiry import HIDDEN, POST, challenge, live_shape, statuses, told
from teeny_hands import hand
from teeny_hands.moltbook import expiry, rules


class ExpirySafetyTest(Scratch):
    def test_when_accepts_lowercase_z_and_rejects_bad_types(self):
        self.assertEqual(expiry.when("2026-09-14T07:05:00z"), T0 + 5 * MINUTE)
        for bad in (123, True, [], {}, "   ", "99999-99-99T00:00:00Z"):
            self.assertIsNone(expiry.when(bad))

    def test_tell_rejects_booleans_and_non_finite_timestamps_and_scrubs_surrogates(self):
        for bad_id in (True, False, "1", None, 1.5):
            with self.subTest(pending_id=bad_id), self.assertRaises(hand.HandError):
                expiry.tell(bad_id, "comment", HIDDEN, T0, {})  # type: ignore[arg-type]

        for bad_at in (True, False, float("nan"), float("inf"), float("-inf"), "now"):
            with self.subTest(expired_at=bad_at), self.assertRaises(hand.HandError):
                expiry.tell(1, "comment", HIDDEN, bad_at, {})  # type: ignore[arg-type]

        ok = expiry.tell(
            42,
            "post",
            "post-\ud800-id",
            T0 - MINUTE,
            {"title": "bad \ud800 title", "submolt": "builds\udfff", "body": "words \ud800 here"},
        )
        self.assertTrue(ok)
        [stim] = told()
        self.assertEqual(stim["payload"]["post_id"], "post-\ufffd-id")
        self.assertIn("bad \ufffd title", stim["text"])
        self.assertIn("words \ufffd here", stim["text"])
        json.dumps(stim, ensure_ascii=False).encode("utf-8")

    def test_sweep_survives_out_of_range_and_non_finite_timestamps_without_rolling_back_valid_rows(self):
        # Row 1: negative huge epoch (-1e20) that previously crashed datetime.fromtimestamp inside transaction
        challenge("comment", None, None, at=-1e20)
        # Row 2: non-finite +inf at timestamp (SQLite binds NaN as NULL, whereas +inf stores in REAL NOT NULL)
        challenge("comment", None, None, at=float("inf"))
        # Row 3: valid recently expired challenge
        conn = rules.db()
        conn.execute(
            "INSERT INTO moltbook_comments (comment_id, post_id, parent_id, at, status, body)"
            " VALUES (?, ?, NULL, ?, 'needs_verification', 'valid body')",
            (HIDDEN, POST, T0 - 10 * MINUTE),
        )
        conn.close()
        challenge("comment", HIDDEN, live_shape(T0 - MINUTE))

        out = expiry.sweep()
        # Row 1 (-1e20) and Row 3 expired; Row 2 (NaN) recorded as error without aborting Row 3!
        self.assertEqual(out["expired"], 2)
        self.assertEqual(out["told"], 1)
        self.assertEqual(len(out["errors"]), 1)
        self.assertEqual(statuses(), ["expired", "needs_verification", "expired"])

    def test_concurrently_verified_row_is_never_falsely_told_as_expired(self):
        pid = challenge("comment", HIDDEN, live_shape(T0 - MINUTE))
        real_db = rules.db()
        try:
            # Intercept transaction entry to simulate operator verifying the row just before UPDATE runs.
            orig_tx = hand.transaction

            def racing_tx(conn):
                other = rules.db()
                try:
                    other.execute("UPDATE moltbook_pending SET status = 'verified' WHERE id = ?", (pid,))
                finally:
                    other.close()
                return orig_tx(conn)

            hand.transaction = racing_tx
            try:
                out = expiry.sweep(real_db)
            finally:
                hand.transaction = orig_tx
        finally:
            real_db.close()

        self.assertEqual(out, {"expired": 0, "told": 0})
        self.assertEqual(statuses(), ["verified"])
        self.assertEqual(told(), [])
