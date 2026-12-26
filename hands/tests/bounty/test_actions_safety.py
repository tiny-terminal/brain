"""hands/bounty where a slip costs the prize: an address cut short, a claim
skipped after a failed read, a payment the bounty never heard of, and times
and ids that are not numbers."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parents[1]
for path in (str(TESTS), str(TESTS.parent / "lib")):
    if path not in sys.path:
        sys.path.insert(0, path)

from bounty import test_bounty as base  # noqa: E402 - as a module, so its tests are not collected here
from wallet.support import DAY, HOUR, STRANGER, T0, WINNER, HttpStatus, Scratch  # noqa: E402
from teeny_hands import hand  # noqa: E402
from teeny_hands.bounty import actions, store  # noqa: E402
from teeny_hands.wallet import pay as wallet_pay, solana, store as wallet_store  # noqa: E402

DEADLINE = T0 + 2 * DAY
BODY = {"title": "t", "rules": "r", "prize_usdc": "25", "deadline": DEADLINE, "channels": ["x"]}
LIMIT = actions._TEXT_CHARS


class SafetyCase(Scratch):
    def setUp(self) -> None:
        super().setUp()
        self.configure(X_BOT_USERNAME="teenydroid", MOLTBOOK_AGENT_NAME="teenydroid")
        self.bounty_id = actions.open_bounty(BODY)["bounty"]["id"]

    def row(self) -> dict:
        conn = wallet_store.db()
        try:
            return dict(store.get(conn, self.bounty_id))
        finally:
            conn.close()

    def entries(self) -> list[dict]:
        conn = wallet_store.db()
        try:
            return [dict(r) for r in conn.execute("SELECT * FROM bounty_entries ORDER BY id")]
        finally:
            conn.close()

    def store_entry(self, source_id: str, author: str, text: str, created: float | None) -> None:
        conn = wallet_store.db()
        try:
            actions._store_entry(conn, store.get(conn, self.bounty_id), "x", source_id, author, text, created)
        finally:
            conn.close()

    def picked(self) -> None:
        """alice's entry won, announced in post 1200."""
        self.store_entry("1101", "alice", "my meme", T0 + HOUR)
        at = DEADLINE + HOUR
        conn = wallet_store.db()
        try:
            conn.execute("UPDATE bounties SET status = 'picked', winner_entry_id = ?, picked_at = ?, public_at = ?,"
                         " x_post_id = '1001', winner_post_id = '1200' WHERE id = ?", (self.entries()[0]["id"], at, at, self.bounty_id))
        finally:
            conn.close()
        self.at(DEADLINE + 2 * HOUR)

    def auto_claim(self) -> str | None:
        conn = wallet_store.db()
        try:
            return actions._auto_claim(conn, store.get(conn, self.bounty_id))
        finally:
            conn.close()

    def claimed(self) -> None:
        self.picked()
        self.store_entry("1302", "alice", f"thanks {WINNER}", DEADLINE + 2 * HOUR)
        self.assertEqual(self.auto_claim(), WINNER)
        self.at(DEADLINE + 15 * HOUR)


class ClipTest(SafetyCase):
    def test_an_address_across_the_cut_is_claimed_whole(self):
        short = STRANGER[:-1]
        self.assertTrue(solana.is_address(short), "a cut address that still reads as one is the hazard")
        self.picked()
        self.store_entry("1302", "alice", "x" * (LIMIT - len(short) - 1) + " " + STRANGER + " thanks", DEADLINE + 2 * HOUR)
        self.assertEqual(self.auto_claim(), STRANGER)

    def test_the_start_of_a_longer_run_across_the_cut_is_no_address(self):
        self.picked()
        signature = STRANGER + STRANGER  # 88 characters, as a transaction's signature
        self.store_entry("1302", "alice", "x" * (LIMIT - 45) + " " + signature, DEADLINE + 2 * HOUR)
        self.assertIsNone(self.auto_claim())

    def test_a_second_address_past_the_cut_keeps_the_claim_ambiguous(self):
        self.picked()
        self.store_entry("1302", "alice", f"{WINNER} " + "la " * LIMIT + STRANGER, DEADLINE + 2 * HOUR)
        self.assertIsNone(self.auto_claim())
        self.assertIsNone(self.row()["claim_address"])


class CollectTest(SafetyCase):
    def test_a_failed_read_never_skips_the_winners_claim(self):
        self.picked()
        at = "2026-09-16T09:00:00Z"  # DEADLINE + 2h
        replies = {
            "1001": [{"id": "1500", "authorUsername": "bob", "text": "robbed", "createdAt": at}],
            "1200": [{"id": "1302", "authorUsername": "alice", "text": f"mine: {WINNER}", "createdAt": at}],
        }
        down = {"1200"}

        def read(conversation: str, since_id: str | None = None) -> list[dict]:
            if conversation in down:
                raise hand.HandError("X answered 503")
            return [p for p in replies[conversation] if since_id is None or int(p["id"]) > int(since_id)]

        with mock.patch.object(actions, "_x_replies", read):
            self.assertIn("x", actions.entries(self.bounty_id)["failed"])
            down.clear()
            self.assertEqual(actions.entries(self.bounty_id).get("claimed"), WINNER)
        self.assertEqual([e["source_id"] for e in self.entries()], ["1101", "1500", "1302"])


class ReconcileTest(SafetyCase):
    def pay_directly(self) -> dict:
        """The wallet paid, and the run stopped before the bounty was marked."""
        body = {"to": WINNER, "amount_usdc": "25", "purpose": "bounty", "ref": str(self.bounty_id)}
        return wallet_pay.pay(body)["paid"]

    def test_a_prize_the_wallet_already_paid_is_marked_paid(self):
        self.claimed()
        paid = self.pay_directly()
        self.at(DEADLINE + 20 * HOUR)
        with self.assertRaises(hand.Refused) as caught:
            actions.pay(self.bounty_id)
        self.assertEqual(caught.exception.detail["rule"], "duplicate")
        row = self.row()
        self.assertEqual((row["status"], row["payment_id"], row["paid_at"]), ("paid", paid["payment_id"], DEADLINE + 15 * HOUR))
        self.assertEqual(self.core.methods().count("openhuman.wallet_execute_prepared"), 1)
        [owed] = actions.announcements()["paid"]
        self.assertEqual(owed["id"], self.bounty_id)

    def test_a_payment_already_in_doubt_marks_the_bounty_in_doubt(self):
        self.claimed()
        self.core.answers["openhuman.wallet_execute_prepared"] = HttpStatus(504)
        with self.assertRaises(hand.HandError):
            self.pay_directly()
        with self.assertRaises(hand.Refused) as caught:
            actions.pay(self.bounty_id)
        self.assertEqual(caught.exception.detail["rule"], "duplicate")
        row = self.row()
        self.assertEqual((row["status"], row["paid_at"]), ("in_doubt", None))
        self.assertIsNotNone(row["payment_id"])


class NumberTest(SafetyCase):
    def test_a_deadline_that_is_not_a_finite_number_is_refused(self):
        for deadline in (float("nan"), 10**400):
            with self.subTest(deadline=str(deadline)[:8]), self.assertRaises(hand.Refused) as caught:
                actions.open_bounty({**BODY, "deadline": deadline})
            self.assertEqual(caught.exception.detail["rule"], "deadline")

    def test_an_entry_with_no_real_time_is_late(self):
        self.store_entry("1101", "alice", "my meme", actions._ts(float("nan")))
        self.assertEqual(self.entries()[0]["late"], 1)

    def test_pick_and_claim_take_whole_ids_only(self):
        for bad in (self.bounty_id + 0.9, True, float("inf"), 2**63):
            with self.subTest(bad=bad):
                text = {"reasons": "funny", "text": f"bounty #{self.bounty_id}: @alice"}
                for call, body in (
                    (actions.pick, {"bounty_id": bad, "entry_id": 1, **text}),
                    (actions.pick, {"bounty_id": self.bounty_id, "entry_id": bad, **text}),
                    (actions.claim, {"bounty_id": bad, "address": WINNER, "source_id": "1302"}),
                ):
                    with self.assertRaises(hand.Refused) as caught:
                        call(body)
                    self.assertEqual(caught.exception.detail["rule"], "ids")


if __name__ == "__main__":
    unittest.main()
