"""The original-post outcome ledger: every no-post outcome has a cause,
without changing the publish contract or copying secrets into diagnostics."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sqlite3
from unittest import mock

from x.support import HOUR, T0, Guard, Scratch, me
from teeny_hands import hand
from teeny_hands.x import cli, publish
from teeny_hands.x.client import XError


class RefusalRecord(Scratch):
    def setUp(self):
        super().setUp()
        self.at(T0)
        me(self.x, "1000")
        self.guard = Guard()
        patcher = mock.patch.object(publish, "check_outbound", self.guard)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ["TEENY_WAKE_JOB"] = "gm-catchup"
        self.addCleanup(os.environ.pop, "TEENY_WAKE_JOB", None)
        conn = publish._db()
        conn.close()

    def quotable(self, post_id: str, author_id: str, username: str) -> None:
        self.x.route("GET", f"/2/tweets/{post_id}", {
            "data": {"id": post_id, "text": "shipped a memory layer", "author_id": author_id,
                     "conversation_id": post_id},
            "includes": {"users": [{"id": author_id, "username": username}]},
        })

    def rows(self):
        conn = hand.db()
        try:
            return [dict(row) for row in conn.execute(
                "SELECT at, kind, job, reason, detail FROM x_post_refusals ORDER BY id")]
        finally:
            conn.close()

    def refusal(self, exc: hand.Refused, expected: str, body=None, method="post"):
        with self.assertRaises(hand.Refused) as caught:
            getattr(publish, method)(body or {"text": "the lab is quiet", "anchor": "hn:1"})
        self.assertIs(caught.exception, exc)
        self.assertEqual(self.x.writes(), [])
        self.assertEqual([(row["kind"], row["job"], row["reason"]) for row in self.rows()],
                         [("quote" if (body or {}).get("quote_of") else method, "gm-catchup", expected)])

    def test_every_reason_code_writes_exactly_one_row(self):
        cases = [
            ("daily_cap", "check_daily_cap", hand.Refused("cap", rule="daily_cap", cap=3)),
            ("gap", "check_gap", hand.Refused("gap", rule="gap", wait_seconds=60)),
            ("paused", "check_paused", hand.Refused("paused", rule="paused", status=402)),
            ("quote_cap", "check_daily_cap", hand.Refused("cap", rule="quote_cap", cap=1)),
            ("quote_gap", "check_gap", hand.Refused("gap", rule="quote_gap", wait_seconds=60)),
            ("community", "check_community", hand.Refused("community", rule="community", author_id="42")),
            ("peer_rotation", "check_peer_rotation", hand.Refused("rotation", rule="peer_rotation", author_id="42")),
            ("link_budget", "check_link_budget", hand.Refused("links", rule="link_budget", sent_today=1)),
            ("attachments", "check_attachments", hand.Refused("media", rule="attachments")),
            ("length", "check_length", hand.Refused("long", rule="length", length=281)),
            ("voice", "check_voice", hand.Refused("voice", rule="voice")),
            ("thread", "check_thread_size", hand.Refused("thread", rule="thread", posts=1)),
        ]
        for reason, path, exc in cases:
            with self.subTest(reason=reason):
                body = {"posts": ["one", "two"], "anchor": "hn:1"} if reason == "thread" else None
                if reason in {"community", "peer_rotation"}:
                    body = {"text": "one", "quote_of": "555"}
                    self.quotable("555", "42", "builder")
                target = publish if path == "check_paused" else publish.rules
                with mock.patch.object(target, path, side_effect=exc):
                    self.refusal(exc, reason, body=body, method="thread" if reason == "thread" else "post")
                conn = hand.db()
                conn.execute("DELETE FROM x_post_refusals")
                conn.commit()
                conn.close()

    def test_held_and_guard_refusals_have_reason_codes(self):
        for kind, expected in (("hold", "held"), ("refuse", "guard")):
            with self.subTest(kind=kind):
                self.guard.kind = kind
                with self.assertRaises(hand.Refused):
                    publish.post({"text": "one", "anchor": "hn:1"})
                self.assertEqual(self.rows()[0]["reason"], expected)
                conn = hand.db()
                conn.execute("DELETE FROM x_post_refusals")
                conn.commit()
                conn.close()

    def test_an_unlabelled_refusal_is_unknown(self):
        exc = hand.Refused("a new guard said no")
        with mock.patch.object(publish.rules, "check_gap", side_effect=exc):
            self.refusal(exc, "unknown")

    def test_successful_post_thread_and_quote_write_no_refusal(self):
        for index, (method, body, texts) in enumerate([
            ("post", {"text": "one", "anchor": "hn:1"}, ["one"]),
            ("thread", {"posts": ["two", "three"], "anchor": "hn:1"}, ["two", "three"]),
            ("post", {"text": "four", "quote_of": "555"}, ["four https://x.com/builder/status/555"]),
        ]):
            with self.subTest(method=method, body=body):
                if body.get("quote_of"):
                    self.quotable("555", "42", "builder")
                for index, text in enumerate(texts):
                    self.x.route("POST", "/2/tweets", {"data": {"id": str(100 + index)}}, status=201,
                                 when=lambda seen, expected=text: seen.json()["text"] == expected)
                getattr(publish, method)(body)
                self.assertEqual(self.rows(), [])
                self.at(T0 + 10 * HOUR)
                conn = hand.db()
                conn.execute("DELETE FROM x_posts")
                conn.commit()
                conn.close()

    def test_dry_run_post_and_thread_are_recorded(self):
        self.configure(DRY_RUN="1")
        self.assertTrue(publish.post({"text": "one", "anchor": "hn:1"})["dry_run"])
        self.assertTrue(publish.thread({"posts": ["one", "two"], "anchor": "hn:1"})["dry_run"])
        self.assertEqual([row["reason"] for row in self.rows()], ["dry_run", "dry_run"])
        self.assertEqual([row["kind"] for row in self.rows()], ["post", "thread"])

    def test_x_error_before_a_post_is_recorded(self):
        self.x.route("POST", "/2/tweets", {"title": "Forbidden"}, status=403)
        with self.assertRaises(XError):
            publish.post({"text": "one", "anchor": "hn:1"})
        self.assertEqual(self.rows()[0]["reason"], "x_error")
        self.assertEqual(json.loads(self.rows()[0]["detail"]), {"status": 403})

    def test_same_refusal_and_cli_exit_code(self):
        exc = hand.Refused("cap", rule="daily_cap", cap=0)
        with mock.patch.object(publish.rules, "check_daily_cap", side_effect=exc):
            with self.assertRaises(hand.Refused) as caught:
                publish.post({"text": "one", "anchor": "hn:1"})
            self.assertIs(caught.exception, exc)
            with mock.patch.object(cli.hand, "read_body", return_value={"text": "one", "anchor": "hn:1"}):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    code = cli.main(["post"])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out.getvalue())["rule"], "daily_cap")

    def test_since_is_oldest_first_and_bounded(self):
        conn = publish._db()
        try:
            for hours, kind, reason in ((72, "post", "gap"), (2, "thread", "held"), (1, "quote", "paused")):
                self.at(T0 - hours * HOUR)
                publish._record(conn, kind, reason)
        finally:
            conn.close()
        self.at(T0)
        self.assertEqual([row["reason"] for row in publish.refusals(48)["refusals"]], ["held", "paused"])
        self.assertEqual(publish.refusals()["since"], 24)
        for value in (0, -1, 1.5, True, "48", 8761):
            with self.subTest(value=value), self.assertRaises(hand.HandError):
                publish.refusals(value)

    def test_locked_or_read_only_ledger_preserves_the_refusal(self):
        exc = hand.Refused("cap", rule="daily_cap")
        broken = mock.Mock()
        broken.execute.side_effect = sqlite3.OperationalError("database is locked")
        record = publish._record
        with mock.patch.object(publish.rules, "check_daily_cap", side_effect=exc):
            with mock.patch.object(publish, "_record", side_effect=lambda conn, *args: record(broken, *args)):
                with self.assertRaises(hand.Refused) as caught:
                    publish.post({"text": "one", "anchor": "hn:1"})
        self.assertIs(caught.exception, exc)
        broken.execute.assert_called_once()

    def test_details_redact_urls_and_key_shaped_values(self):
        exc = hand.Refused("no", rule="mystery", source="https://example.com/?token=abc",
                           api_key="do-not-copy", nested={"access_token": "also-secret", "count": 2})
        with mock.patch.object(publish.rules, "check_gap", side_effect=exc):
            self.refusal(exc, "mystery")
        raw = self.rows()[0]["detail"]
        self.assertNotIn("example.com", raw)
        self.assertNotIn("do-not-copy", raw)
        self.assertNotIn("also-secret", raw)
        detail = json.loads(raw)
        self.assertEqual(detail["api_key"], "[redacted]")
        self.assertEqual(detail["nested"]["access_token"], "[redacted]")
        self.assertEqual(detail["nested"]["count"], 2)

    def test_a_retry_appends_one_row_per_attempt(self):
        exc = hand.Refused("paused", rule="paused")
        with mock.patch.object(publish, "check_paused", side_effect=exc):
            for _ in range(2):
                with self.assertRaises(hand.Refused) as caught:
                    publish.post({"text": "one", "anchor": "hn:1"})
                self.assertIs(caught.exception, exc)
        self.assertEqual([row["reason"] for row in self.rows()], ["paused", "paused"])


if __name__ == "__main__":
    import unittest
    unittest.main()
