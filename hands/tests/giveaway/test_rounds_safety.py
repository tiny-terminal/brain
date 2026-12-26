"""What must hold when a round meets bad input or a bad moment: nothing is
announced that hands.db cannot record, one handle is paid once, a failed X
lookup never voids a round, a distribution always opens with its claim
window, and a settled round's file reaches the diary.

Runs alone: python3 hands/tests/giveaway/test_rounds_safety.py"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

HANDS = Path(__file__).resolve().parents[2]
for path in (HANDS / "tests", HANDS / "lib"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from giveaway import contract  # noqa: E402
from giveaway.support import DAY, DEADLINE, HOUR, T0, GiveawayCase, address, iso  # noqa: E402
from teeny_hands import hand  # noqa: E402
from teeny_hands.giveaway import chain, eligibility, publish, rounds, store  # noqa: E402

TINY = 10**6


class SafetyCase(GiveawayCase):
    def query(self, sql: str, *args) -> list[dict]:
        conn = store.db()
        try:
            return [dict(r) for r in conn.execute(sql, args).fetchall()]
        finally:
            conn.close()

    def round_file(self) -> dict:
        """The round file, through the /rewards page's own parser."""
        conn = store.db()
        try:
            return contract.parse_round(publish.text(publish.round_json(conn, store.get(conn, 1))))
        finally:
            conn.close()

    def diary(self, *failures: Exception | None) -> list[dict]:
        """Stands in for the push to the diary: each push takes the next of
        `failures` (None: it lands). Returns the round files that landed."""
        landed: list[dict] = []
        queue = list(failures)

        def push(round_id: int, round_text: str, index_text: str) -> bool:
            failure = queue.pop(0) if queue else None
            if failure is not None:
                raise failure
            landed.append(json.loads(round_text))
            return True

        patch = mock.patch.object(publish, "_push", push)
        patch.start()
        self.addCleanup(patch.stop)
        return landed


class OpenRecordsWhatItAnnouncesTest(SafetyCase):
    """The post goes out before the row is written, so a value the table
    refuses must be refused first."""

    def refused_unposted(self, rule: str, **overrides) -> None:
        with self.assertRaises(hand.Refused) as caught:
            rounds.open_round(self.open_body(**overrides))
        self.assertEqual(caught.exception.detail["rule"], rule)
        self.assertEqual(self.web.requests("POST", "/2/tweets"), [])
        self.assertEqual(self.query("SELECT id FROM giveaway_rounds"), [])

    def test_a_nan_deadline_is_refused_before_the_post(self):
        self.refused_unposted("deadline", deadline=json.loads("NaN"))

    def test_a_prompt_that_is_not_valid_text_is_refused_before_the_post(self):
        self.refused_unposted("prompt", prompt=json.loads('"worst advice \\ud83d"'))

    def test_a_threshold_past_64_bits_is_refused_before_the_post(self):
        with mock.patch.object(rounds, "_followers", lambda: 800):
            self.refused_unposted("threshold", format="milestone", threshold=2**63, best_reply_tiny="0")

    def test_the_largest_values_that_fit_still_open(self):
        with mock.patch.object(rounds, "_followers", lambda: 800):
            self.opened(format="milestone", threshold=2**63 - 1, best_reply_tiny="0", pool_tiny="80000",
                        prompt="worst advice \U0001f600")
        self.assertEqual(self.row()["threshold"], 2**63 - 1)


class OneHandleOnePrizeTest(SafetyCase):
    """Two accounts can hold one handle in turn while a round is open."""

    def drawn(self) -> list[dict]:
        self.at(DEADLINE + 25 * HOUR)
        rounds.draw_round(1)
        return self.query("SELECT * FROM giveaway_draws WHERE kind IS NOT NULL")

    def test_a_handle_two_accounts_held_is_drawn_and_paid_once(self):
        self.opened()
        self.entrant(1, "alice")
        self.entrant(2, "alice")
        won = self.drawn()
        self.assertEqual([(w["address"], w["amount_raw"]) for w in won], [(address(1), 20_000 * TINY)])
        parsed = self.round_file()
        self.assertEqual(parsed["draw_order"], ["alice"])
        self.assertEqual(contract.check_draw(parsed), {"seed": True, "order": True, "winners": True})

    def test_a_full_round_with_a_shared_handle_still_settles_within_its_pool(self):
        self.opened()
        for n, handle in enumerate(("alice", "alice", "bob", "carol", "dave"), 1):
            self.entrant(n, handle)
        self.drawn()
        self.diary()
        chain.use(self.chain_fake)
        rounds.settle_round(1)
        self.assertEqual(self.row()["status"], "settled")
        self.assertEqual(self.chain_fake.created[0]["total_amount"], 80_000 * TINY)
        self.assertEqual(sorted(c["handle"] for c in self.round_file()["claims"]), ["alice", "bob", "carol", "dave"])

    def held_and_good(self, held: int, good: int) -> None:
        self.opened()
        self.entrant(held, "alice", status="held", hold_id=3)
        self.entrant(good, "alice")
        self.assertEqual([w["address"] for w in self.drawn()], [address(good)])
        self.assertEqual(self.round_file()["entrants"], [{"handle": "alice", "eligible": True, "reason": eligibility.OK}])

    def test_a_held_account_never_takes_the_prize_of_its_handles_next_owner(self):
        self.held_and_good(1, 2)

    def test_a_held_account_never_takes_the_prize_of_its_handles_first_owner(self):
        self.held_and_good(2, 1)


class FailedLookupTest(SafetyCase):
    def setUp(self) -> None:
        super().setUp()
        self.opened(pool_tiny="20000", winners=1, best_reply_tiny="0")
        self.uid = self.entrant(1, "alice", follows=None)
        self.at(DEADLINE + HOUR)

    def test_a_lookup_x_answered_with_an_error_is_not_spent_and_the_draw_still_pays(self):
        for status in (429, 503):
            self.web.route("GET", "/2/users", {"title": "try later"}, status=status)
            with self.assertRaises(hand.HandError):
                rounds.draw_round(1)
            self.assertEqual((self.row()["status"], self.row()["lookups_used"]), ("open", 0))
        self.users_route([{"id": self.uid, "username": "alice", "created_at": iso(T0 - 400 * DAY),
                           "public_metrics": {"followers_count": 99}, "connection_status": ["followed_by"]}])
        self.assertEqual(rounds.draw_round(1)["winners"], ["alice"])
        self.assertEqual((self.row()["status"], self.row()["lookups_used"]), ("drawn", 1))

    def test_a_lookup_that_may_have_been_billed_stays_counted(self):
        self.web.route("GET", "/2/users", raw=b"<html>")
        with self.assertRaises(hand.HandError):
            rounds.draw_round(1)
        self.assertEqual(self.row()["lookups_used"], 1)


class SettleSafetyCase(SafetyCase):
    def setUp(self) -> None:
        super().setUp()
        self.opened(best_reply_tiny="0", pool_tiny="80000")
        for n, handle in enumerate(("alice", "bob", "carol", "dave"), 1):
            self.entrant(n, handle)
        self.at(DEADLINE + HOUR)
        rounds.draw_round(1)


class ClaimWindowTest(SettleSafetyCase):
    def test_a_distribution_held_up_past_its_clawback_opens_with_a_full_window(self):
        landed = self.diary()
        rounds.settle_round(1)  # the chain step is not ready: the round stays drawn
        self.assertEqual(self.row()["status"], "drawn")
        chain.use(self.chain_fake)
        late = DEADLINE + 32 * DAY
        self.at(late)
        rounds.due()
        self.assertEqual(self.chain_fake.closed, [])  # not taken back in the run that made it
        self.assertEqual(self.row()["status"], "settled")
        self.assertEqual(self.chain_fake.created[0]["clawback_ts"], int(late + 30 * DAY))
        self.assertEqual(landed[-1]["clawback_at"], publish.iso(late + 30 * DAY))

    def test_a_short_wait_keeps_the_published_date(self):
        landed = self.diary()
        rounds.settle_round(1)
        self.at(DEADLINE + 2 * HOUR)
        rounds.settle_round(1)
        self.assertEqual(self.row()["clawback_at"], DEADLINE + HOUR + 30 * DAY)
        self.assertEqual(len(landed), 1)

    def test_a_create_that_may_be_on_chain_keeps_its_date(self):
        self.diary()
        rounds.settle_round(1)
        stored = self.row()["clawback_at"]
        conn = store.db()
        conn.execute("INSERT INTO giveaway_chain (round_id, op, state, blockhash, created_at, updated_at)"
                     " VALUES (1, 'create', 'in_doubt', 'x', 0, 0)")
        conn.close()
        chain.use(self.chain_fake)
        self.at(DEADLINE + 32 * DAY)
        rounds.settle_round(1)
        self.assertEqual(self.chain_fake.created[0]["clawback_ts"], int(stored))

    def test_an_expired_in_doubt_create_is_marked_dead_and_refreshes_clawback(self):
        landed = self.diary()
        rounds.settle_round(1)
        conn = store.db()
        conn.execute("INSERT INTO giveaway_chain (round_id, op, state, blockhash, created_at, updated_at)"
                     " VALUES (1, 'create', 'in_doubt', 'expired-bh', 0, 0)")
        conn.close()

        def settle_expired(db_conn, attempt, _plan):
            db_conn.execute("UPDATE giveaway_chain SET state = 'dead' WHERE id = ?", (attempt["id"],))
            return None

        self.chain_fake._settle_create = settle_expired
        chain.use(self.chain_fake)
        late = DEADLINE + 20 * DAY
        self.at(late)
        rounds.settle_round(1)
        self.assertEqual(self.chain_fake.created[0]["clawback_ts"], int(late + 30 * DAY))
        self.assertEqual(landed[-1]["clawback_at"], publish.iso(late + 30 * DAY))
        conn = store.db()
        state = conn.execute("SELECT state FROM giveaway_chain WHERE round_id = 1 AND op = 'create'").fetchone()[0]
        conn.close()
        self.assertEqual(state, "dead")


class SettledFileTest(SettleSafetyCase):
    def test_a_settled_file_whose_push_failed_is_published_by_the_next_run(self):
        landed = self.diary(None, hand.HandError("the push failed"))
        chain.use(self.chain_fake)
        out = rounds.settle_round(1)
        self.assertEqual(out["publish"], {"error": "the push failed"})
        self.assertEqual(out["round"]["status"], "settled")
        self.assertEqual([f["status"] for f in landed], ["drawn"])  # the page has no distributor yet
        self.at(DEADLINE + 2 * HOUR)
        rounds.due()
        self.assertEqual([f["status"] for f in landed], ["drawn", "settled"])
        self.assertEqual(landed[-1]["distributor"], self.row()["distributor"])
        self.assertNotIn("published_late", rounds.due()["settle"])  # once is enough
        self.assertEqual((len(landed), len(self.chain_fake.created)), (2, 1))


if __name__ == "__main__":
    unittest.main()
