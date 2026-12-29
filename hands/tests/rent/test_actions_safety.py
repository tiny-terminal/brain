"""hands/rent when RentAHuman's answers are odd or lost: an application's own
price in any shape, a second hire after a lost accept, a price that would slip
under a cap, evidence that will not download, and work with no id. Each of
these spent money, or lost a job, before it was fixed."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

HANDS = Path(__file__).resolve().parents[2]
for entry in (HANDS / "tests", HANDS / "lib"):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

from rent.support import GOOD, HOUR, T0, Crash, Scratch, create_bounty, created, preview  # noqa: E402
from teeny_hands import hand  # noqa: E402
from teeny_hands.rent import actions  # noqa: E402

INF = float("inf")  # what json reads 1e999 as


def lost(args):
    raise Crash()


class Posted(Scratch):
    """One bounty posted at $18 of pay, $23.60 all in, that nobody is hired for."""

    def setUp(self) -> None:
        super().setUp()
        self.rah.on("create_bounty", create_bounty(2360))
        actions.post(dict(GOOD))
        self.rah.on("accept_application", {"hireId": "h1", "conversationId": "c1", "cost": {"amount": 2360}})
        self.rah.on("list_hires", {"data": []})
        self.rah.on("list_messages", {"data": []})
        self.rah.on("list_applications", {"data": []})
        self.rah.on("get_bounty", created())


class OwnPriceTest(Posted):
    def test_a_price_of_their_own_is_refused_in_any_shape(self) -> None:
        for named in ({"proposedPrice": 18.99},  # was cut to the $18 posted
                      {"proposedPay": {"amount": 1800.5}},
                      {"proposedPrice": "400"}, {"proposedPrice": "$1,400.00"}, {"proposedPrice": "400 USD"},
                      {"proposedPay": {"amount": "40000", "currency": "usd"}},
                      {"offers": [{"amount": 40000}]}, {"offers": [{"price": {"amount": 40000}}]},
                      {"proposedPrice": INF}):
            with self.subTest(named=named):
                self.rah.on("get_application", {"id": "a7", "bountyId": "b1", **named})
                with self.assertRaises(hand.Refused) as caught:
                    actions.accept({"job": 1, "application": "a7"})
                self.assertIn("price of its own", caught.exception.reason)
        self.assertEqual(self.rah.made("accept_application"), [])
        self.assertEqual(self.jobs()[0]["status"], "posted")

    def test_the_posted_pay_and_plain_text_are_no_price_of_their_own(self) -> None:
        for named in ({"proposedPrice": 18}, {"proposedPrice": 1800}, {"proposedPrice": "18.00"},
                      {"proposedPay": {"amount": "1800"}}, {"offerId": "40000"}, {"paymentStatus": "none"},
                      {"offers": []}):
            with self.subTest(named=named):
                self.assertEqual(actions._own_price({"id": "a7", "bountyId": "b1", **named}, 1800), [])

    def test_pay_with_cents_is_matched_to_the_cent(self) -> None:
        self.assertEqual(actions._own_price({"proposedPrice": 18.7}, 1870), [])
        self.assertEqual(actions._own_price({"proposedPrice": 19}, 1870), ["proposedPrice"])

    def test_auto_accept_passes_over_a_price_written_as_text(self) -> None:
        self.rah.on("list_applications", {"data": [{"id": "a1"}, {"id": "a2"}]})
        self.rah.on("get_application", lambda a: {"id": a["applicationId"], "bountyId": "b1",
                                                  **({"proposedPrice": "400"} if a["applicationId"] == "a1" else {})})
        self.at(T0 + 7 * HOUR)
        self.assertEqual(actions.poll()["errors"], [])
        self.assertEqual([c.arguments["applicationId"] for c in self.rah.made("accept_application")], ["a2"])


class LostAcceptTest(Posted):
    def setUp(self) -> None:
        super().setUp()
        self.rah.on("accept_application", lost, {"hireId": "h2", "conversationId": "c2", "cost": {"amount": 2360}})
        with self.assertRaises(hand.HandError):
            actions.accept({"job": 1, "application": "a7"})

    def accepted(self) -> list[str]:
        return [c.arguments["applicationId"] for c in self.rah.made("accept_application")]

    def test_nobody_else_is_hired_when_the_lost_accept_went_through(self) -> None:
        self.rah.on("list_hires", {"data": [{"id": "h1", "status": "offered", "cost": {"amount": 2360}}]})
        with self.assertRaises(hand.Refused) as caught:
            actions.accept({"job": 1, "application": "a8"})
        self.assertIn("hired already", caught.exception.reason)
        self.assertEqual(self.accepted(), ["a7"])
        self.rah.on("get_hire", {"id": "h1", "status": "offered", "conversationId": "c1"})
        actions.poll()
        self.assertEqual((self.jobs()[0]["status"], self.jobs()[0]["hire_id"]), ("hired", "h1"))

    def test_nobody_else_is_hired_when_the_hires_cannot_be_read(self) -> None:
        self.rah.on("list_hires", lost)
        with self.assertRaises(hand.HandError):
            actions.accept({"job": 1, "application": "a8"})
        self.assertEqual(self.accepted(), ["a7"])

    def test_someone_else_is_hired_when_it_did_not(self) -> None:
        self.rah.on("list_hires", {"data": [{"id": "h0", "status": "ended"}]})
        self.assertEqual(actions.accept({"job": 1, "application": "a8"})["hire"], "h2")
        self.assertEqual(self.accepted(), ["a7", "a8"])

    def test_the_same_applicant_is_tried_again_with_the_same_key(self) -> None:
        self.assertEqual(actions.accept({"job": 1, "application": "a7"})["status"], "hired")
        self.assertEqual({c.arguments["idempotencyKey"] for c in self.rah.made("accept_application")},
                         {"teeny-rent-1-accept-a7"})


class CostTest(Scratch):
    def real_posts(self) -> int:
        return sum(1 for c in self.rah.made("create_bounty") if not c.arguments.get("dryRun"))

    def test_a_price_below_the_pay_never_slips_under_the_cap(self) -> None:
        self.rah.on("create_bounty", create_bounty(472))  # dollars where cents belong: $400 of pay, "$4.72" all in
        with self.assertRaises(hand.Refused) as caught:
            actions.post(dict(GOOD, price_usd=400))
        self.assertIn("RENT_MAX_PER_BOUNTY_USD", caught.exception.reason)
        self.assertEqual(self.real_posts(), 0)

    def test_the_day_counts_at_least_the_pay(self) -> None:
        self.rah.on("create_bounty", create_bounty(21))
        actions.post(dict(GOOD))
        self.assertEqual(actions.status()["spent_today_cents"], 1800)

    def test_an_infinite_price_posts_nothing(self) -> None:
        self.rah.on("create_bounty", create_bounty(INF))
        with self.assertRaises(hand.HandError) as caught:
            actions.post(dict(GOOD))
        self.assertIn("gave no cost", str(caught.exception))
        self.assertEqual(self.real_posts(), 0)

    def test_an_unreadable_cost_after_the_post_still_lands_it(self) -> None:
        for cost in (INF, float("nan")):
            with self.subTest(cost=cost):
                self.rah.on("create_bounty", lambda a, c=cost: preview(2000) if a.get("dryRun") else
                            created("b1", cost={"total": {"amount": c}}))
                actions.post(dict(GOOD, title=f"Hold a sign about {cost} robots"))
                self.assertEqual((self.jobs()[-1]["status"], self.jobs()[-1]["bounty_id"]), ("posted", "b1"))

    def test_an_unreadable_cost_after_a_hire_still_records_it(self) -> None:
        self.rah.on("create_bounty", create_bounty(2360))
        actions.post(dict(GOOD))
        self.rah.on("accept_application", {"hireId": "h1", "conversationId": "c1", "cost": {"amount": INF}})
        actions.accept({"job": 1, "application": "a7"})
        self.assertEqual((self.jobs()[0]["status"], self.jobs()[0]["hire_id"]), ("hired", "h1"))


class SubmittedTest(Posted):
    def setUp(self) -> None:
        super().setUp()
        actions.accept({"job": 1, "application": "a7"})

    def submit(self, **submission) -> None:
        self.rah.on("get_hire", {"id": "h1", "status": "submitted", "conversationId": "c1", "submission": {
            "status": "pending_review", "attempt": {"used": 0}, "text": "all done", **submission}})

    def test_a_link_that_cannot_be_opened_still_hands_the_work_over(self) -> None:
        self.rah.files["/f/1.mp4"] = b"video"
        # A space in the link raises http.client.InvalidURL, which is no OSError.
        self.submit(id="s1", files=[{"type": "video", "url": f"{self.rah.base}/f/my clip.mp4"},
                                    {"type": "video", "url": f"{self.rah.base}/f/1.mp4", "contentType": "video/mp4"}])
        self.assertEqual(actions.poll()["errors"], [])
        [told] = self.stimuli()
        self.assertEqual(told["kind"], "submitted")
        bad, good = json.loads(told["payload"])["files"]
        self.assertIn("InvalidURL", bad["error"])
        self.assertNotIn("my clip", bad["error"])  # the link is a stranger's words, never passed on unscreened
        self.assertEqual((self.root / good["path"]).read_bytes(), b"video")

    def test_a_file_that_was_not_saved_is_not_counted_as_saved(self) -> None:
        self.submit(id="s1", files=[{"type": "video", "url": f"{self.rah.base}/f/gone.mp4"}])
        actions.poll()
        [told] = self.stimuli()
        self.assertIn("0 file(s) saved", told["text"])
        self.assertIn("1 more could not be saved", told["text"])

    def test_a_files_field_that_is_no_list_still_hands_the_work_over(self) -> None:
        self.submit(id="s1", files={"url": "https://example.com/1.mp4"})
        self.assertEqual(actions.poll()["errors"], [])
        self.assertEqual([s["kind"] for s in self.stimuli()], ["submitted"])

    def test_work_with_no_id_is_never_paid_or_judged(self) -> None:
        for submission in ({}, {"id": None}, {"id": ""}):
            for verdict in ("approve", "reject"):
                with self.subTest(submission=submission, verdict=verdict):
                    self.submit(**submission)
                    with self.assertRaises(hand.Refused) as caught:
                        actions.review({"job": 1, "verdict": verdict, "reason": "It was filmed indoors."})
                    self.assertIn("which submission", caught.exception.reason)
        self.assertEqual(self.rah.made("pay_hire") + self.rah.made("reject_submission"), [])
        self.assertEqual(self.jobs()[0]["status"], "hired")


class DollarUnitAndUnreadableHiresTest(Posted):
    """Explicit dollar prices never match cents, and unreadable list_hires never clears an earlier accept."""

    def test_explicit_dollar_price_matching_cents_is_refused(self) -> None:
        for bad in ("$1,800.00", "$1800", "1800 USD", "1800.00"):
            with self.subTest(bad=bad):
                self.rah.on("get_application", lambda _a, val=bad: {"bountyId": "b1", "proposedPrice": val})
                with self.assertRaisesRegex(hand.Refused, "price of its own"):
                    actions.accept({"job": 1, "application": "app-1"})

    def test_explicit_dollar_price_matching_posted_dollars_still_passes(self) -> None:
        self.rah.on("get_application", lambda _a: {"bountyId": "b1", "proposedPrice": "$18.00"})
        self.rah.on("accept_application", lambda _a: {"hireId": "h-1", "cost": 2360})
        out = actions.accept({"job": 1, "application": "app-1"})
        self.assertEqual(out["status"], "hired")

    def test_unreadable_list_hires_refuses_second_applicant_after_lost_accept(self) -> None:
        self.rah.on("get_application", lambda _a: {"bountyId": "b1"})
        self.rah.on("accept_application", lost)
        with self.assertRaises(actions.api.Uncertain):
            actions.accept({"job": 1, "application": "app-1"})

        for bad_reply in ({}, {"data": None}, {"data": "oops"}, {"data": ["not-a-dict"]}):
            with self.subTest(bad_reply=bad_reply):
                self.rah.on("list_hires", lambda _a, rep=bad_reply: rep)
                self.rah.on("accept_application", lambda _a: {"hireId": "h-2", "cost": 2360})
                with self.assertRaisesRegex(hand.Refused, "could not verify"):
                    actions.accept({"job": 1, "application": "app-2"})

if __name__ == "__main__":
    unittest.main()
