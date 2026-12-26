"""Regression tests for hands/lib/teeny_hands/mail/actions.py."""

from __future__ import annotations

import fcntl
import math
import threading
import types
import unittest
from unittest import mock

from . import support

from teeny_hands import hand  # noqa: E402
from contextlib import contextmanager
from teeny_hands.mail import actions, inbox  # noqa: E402
from teeny_hands.rest import RestError  # noqa: E402


class MailActionsSafetyTest(support.Scratch):
    def test_label_rejects_falsy_non_list_add_or_remove(self):
        for bad in (False, 0, "", {}):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(hand.HandError, '"add" must be a list of labels'):
                    actions.label({"message_id": "<m1@x>", "add": bad, "remove": ["triage"]})
                with self.assertRaisesRegex(hand.HandError, '"remove" must be a list of labels'):
                    actions.label({"message_id": "<m1@x>", "add": ["triage"], "remove": bad})

    def test_rate_limited_handles_non_finite_and_negative_retry_after(self):
        for ra in (math.nan, math.inf, -math.inf, -5.0, True, 10**400):
            with self.subTest(retry_after=ra):
                err = RestError("429", status=429, retry_after=ra)  # type: ignore[arg-type]
                refused = actions._rate_limited(err)
                self.assertEqual(refused.detail["rule"], "rate_limit")
                self.assertNotIn("wait_seconds", refused.detail)

        ok = actions._rate_limited(RestError("429", status=429, retry_after=2.5))
        self.assertEqual(ok.detail["wait_seconds"], 3)

    def test_guarded_rejects_non_string_verdict_fields(self):
        bad_verdict = types.SimpleNamespace(kind="allow", fields={"body": None})
        with mock.patch.object(actions, "check_fields", return_value=bad_verdict):
            with self.assertRaises(hand.HandError):
                actions.guarded({"body": "hello"}, "reply", {})

    def test_contacts_add_rejects_non_string_kind_and_note(self):
        with self.assertRaises(hand.HandError):
            actions.contacts_add("vendor@example.com", 123, None)  # type: ignore[arg-type]
        with self.assertRaises(hand.HandError):
            actions.contacts_add("vendor@example.com", "vendor", 456)  # type: ignore[arg-type]
        with self.assertRaises(hand.HandError):
            actions.contacts_add("vendor@example.com", "vendor", ["bad"])  # type: ignore[arg-type]

    def test_reply_refuses_when_mark_holds_before_mail_send_lock(self):
        mid = "<m-race-mark@x>"
        # Seed a pending row so mark() can transition it to held.
        conn = inbox.db()
        try:
            conn.execute(
                "INSERT INTO mail_messages (message_id, thread_id, sender, subject, received_at, text,"
                " status, note, hold_id, seen_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (mid, "t1", "a@example.com", "hi", "2026-01-01T00:00:00Z", "hi", "pending", None, None, 1.0, 1.0),
            )
        finally:
            conn.close()

        posted = []
        fake_api = mock.Mock()
        fake_api.call.side_effect = lambda method, path, **kw: (
            posted.append((method, path)) if method == "POST" else support.message(mid)
        )
        real_lock = hand.lock
        locks_held = []
        interleaved = False

        @contextmanager
        def racing_lock(name, *args, **kwargs):
            nonlocal interleaved
            if name == "mail-send" and not interleaved:
                interleaved = True
                # Competing mark() runs right before reply() acquires mail-send.
                inbox.mark(mid, "held", "operator hold")
            locks_held.append(name)
            with real_lock(name, *args, **kwargs):
                yield

        with mock.patch.object(actions, "guarded", return_value={"body": "reply text"}), \
             mock.patch.object(hand, "lock", side_effect=racing_lock):
            with self.assertRaises(hand.Refused) as ctx:
                actions.reply({"message_id": mid, "body": "reply text"}, api=fake_api)
        self.assertEqual(ctx.exception.detail.get("rule"), "held")
        self.assertEqual(posted, [])
        # reply() acquires mail-ingest then mail-send; competing mark() acquires mail-send in between.
        self.assertEqual(locks_held, ["mail-ingest", "mail-send", "mail-send"])

    def test_reply_holds_ingest_then_send_and_refuses_when_ingest_holds(self):
        mid = "<m-race-ingest@x>"
        posted = []
        msg = support.message(mid, subject="sus", text="bad")
        msg["agent_armor"] = {"verdict": "review"}

        fake_api = mock.Mock()

        def fake_call(method, path, *args, **kw):
            if method == "POST":
                posted.append((method, path))
                return {"message_id": "<out@x>", "thread_id": "t1"}
            if path.endswith("/messages"):
                return {"messages": [msg]}
            return msg

        fake_api.call.side_effect = fake_call
        real_lock = hand.lock
        seen_locks = []
        interleaved = False

        @contextmanager
        def racing_lock(name, *args, **kwargs):
            nonlocal interleaved
            if name == "mail-ingest" and not interleaved:
                interleaved = True
                # Competing ingest() screens and inserts the held row before reply() acquires mail-ingest.
                inbox.ingest(max_results=5, offer=False, api=fake_api)
            seen_locks.append(name)
            with real_lock(name, *args, **kwargs):
                yield

        with mock.patch.object(actions, "guarded", return_value={"body": "reply text"}), \
             mock.patch.object(hand, "lock", side_effect=racing_lock):
            with self.assertRaises(hand.Refused) as ctx:
                actions.reply({"message_id": mid, "body": "reply text"}, api=fake_api)
        self.assertEqual(ctx.exception.detail.get("rule"), "held")
        self.assertEqual(posted, [])
        # ingest() took mail-ingest then mail-send around its DB insert; reply() took mail-ingest then mail-send.
        self.assertEqual(seen_locks, ["mail-ingest", "mail-send", "mail-ingest", "mail-send"])

    def test_send_refuses_when_contacts_remove_races_before_mail_send_lock(self):
        addr = "friend@example.com"
        actions.contacts_add(addr, "collaborator", None)
        posted = []
        fake_api = mock.Mock()
        fake_api.call.side_effect = lambda method, path, **kw: posted.append((method, path))
        real_lock = hand.lock
        interleaved = False

        @contextmanager
        def racing_lock(name, *args, **kwargs):
            nonlocal interleaved
            if name == "mail-send" and not interleaved:
                interleaved = True
                actions.contacts_remove(addr)
            with real_lock(name, *args, **kwargs):
                yield

        with mock.patch.object(actions, "guarded", return_value={"subject": "hi", "body": "hello"}), \
             mock.patch.object(hand, "lock", side_effect=racing_lock):
            with self.assertRaises(hand.Refused) as ctx:
                actions.send({"to": addr, "subject": "hi", "body": "hello"}, api=fake_api)
        self.assertEqual(ctx.exception.detail.get("rule"), "contacts")
        self.assertEqual(posted, [])

    def test_mark_does_not_block_on_mail_ingest_lock(self):
        mid = "<m-nonblock@x>"
        conn = inbox.db()
        try:
            conn.execute(
                "INSERT INTO mail_messages (message_id, thread_id, sender, subject, received_at, text,"
                " status, note, hold_id, seen_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (mid, "t1", "a@example.com", "hi", "2026-01-01T00:00:00Z", "hi", "pending", None, None, 1.0, 1.0),
            )
        finally:
            conn.close()

        # Simulate a slow ingest() holding mail-ingest across reads.fetch():
        # mark() only needs mail-send and must not block on mail-ingest.
        with hand.lock("mail-ingest"):
            marked = inbox.mark(mid, "held", "operator hold")
            self.assertEqual(marked["status"], "held")

    def test_ingest_offer_skips_message_marked_held_after_pending_snapshot(self):
        mid = "<m-offer-race@x>"
        conn = inbox.db()
        try:
            conn.execute(
                "INSERT INTO mail_messages (message_id, thread_id, sender, subject, received_at, text,"
                " status, note, hold_id, seen_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (mid, "t1", "a@example.com", "hi", "2026-01-01T00:00:00Z", "hi", "pending", None, None, 1.0, 1.0),
            )
        finally:
            conn.close()

        fake_api = mock.Mock()
        fake_api.call.return_value = {"messages": []}
        offered_rows = []
        real_lock = hand.lock
        interleaved = False

        @contextmanager
        def racing_lock(name, *args, **kwargs):
            nonlocal interleaved
            # After ingest() snapshots pending_ids, right before its offer loop takes mail-send,
            # a concurrent mark(mid, "held") commits.
            if name == "mail-send" and not interleaved:
                interleaved = True
                inbox.mark(mid, "held", "operator hold")
            with real_lock(name, *args, **kwargs):
                yield

        with mock.patch.object(hand, "lock", side_effect=racing_lock), \
             mock.patch.object(inbox, "_offer", side_effect=lambda row: offered_rows.append(row["message_id"])):
            res = inbox.ingest(max_results=5, offer=True, api=fake_api)

        self.assertEqual(res["offered"], 0)
        self.assertEqual(offered_rows, [])
        conn = inbox.db()
        try:
            row = conn.execute("SELECT status, note FROM mail_messages WHERE message_id = ?", (mid,)).fetchone()
            self.assertEqual(row["status"], "held")
            self.assertEqual(row["note"], "operator hold")
        finally:
            conn.close()

    def lock_is_held(self, name):
        """Whether someone holds the lock now (flock conflicts between two opens of one file, even in one process)."""
        path = hand.state_dir() / "locks" / f"{name}.lock"
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a+") as fh:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            fcntl.flock(fh, fcntl.LOCK_UN)
            return False

    def test_reply_waits_for_an_ingest_that_judged_the_message_but_has_not_stored_it(self):
        mid = "<m-judged@x>"
        posted, failures, refusals = [], [], []
        judged, may_store, reply_waiting = threading.Event(), threading.Event(), threading.Event()
        msg = support.message(mid, subject="sus", text="bad")

        def fake_call(method, path, *args, **kw):
            if method == "POST":
                posted.append(path)
                return {"message_id": "<out@x>", "thread_id": "t1"}
            return {"messages": [msg]} if path.endswith("/messages") else msg

        fake_api = mock.Mock()
        fake_api.call.side_effect = fake_call

        def screen(text, message):
            # The verdict is in, the held row is not: ingest stops here until reply() has had its chance.
            judged.set()
            if not may_store.wait(20):
                raise AssertionError("ingest was never let go")
            return types.SimpleNamespace(kind="hold", reason="held by the guard", hold_id=7)

        real_lock = hand.lock

        @contextmanager
        def watched_lock(name, *args, **kwargs):
            if threading.current_thread().name == "reply" and self.lock_is_held(name):
                reply_waiting.set()
            with real_lock(name, *args, **kwargs):
                yield

        def run_ingest():
            try:
                inbox.ingest(max_results=5, offer=False, api=fake_api)
            except BaseException as exc:  # noqa: BLE001
                failures.append(exc)

        def run_reply():
            try:
                actions.reply({"message_id": mid, "body": "reply text"}, api=fake_api)
            except hand.Refused as exc:
                refusals.append(exc)
            except BaseException as exc:  # noqa: BLE001
                failures.append(exc)
            finally:
                reply_waiting.set()  # it never waited: let the test end and fail on what it did

        with mock.patch.object(actions, "guarded", return_value={"body": "reply text"}), \
             mock.patch.object(inbox, "_screen", side_effect=screen), \
             mock.patch.object(hand, "lock", side_effect=watched_lock):
            ingesting = threading.Thread(target=run_ingest, name="ingest", daemon=True)
            replying = threading.Thread(target=run_reply, name="reply", daemon=True)
            ingesting.start()
            try:
                self.assertTrue(judged.wait(20))
                replying.start()
                self.assertTrue(reply_waiting.wait(20))
                self.assertEqual(posted, [])
            finally:
                may_store.set()
                ingesting.join(20)
                if replying.ident is not None:
                    replying.join(20)
            self.assertFalse(ingesting.is_alive() or replying.is_alive())
        self.assertEqual(failures, [])
        self.assertEqual(posted, [])
        self.assertEqual([r.detail.get("rule") for r in refusals], ["held"])

    def test_reply_holds_both_locks_through_the_post(self):
        mid = "<m-locks@x>"
        held = {}

        def fake_call(method, path, *args, **kw):
            held[method] = (self.lock_is_held("mail-ingest"), self.lock_is_held("mail-send"))
            return {"message_id": "<out@x>", "thread_id": "t1"} if method == "POST" else support.message(mid)

        fake_api = mock.Mock()
        fake_api.call.side_effect = fake_call
        with mock.patch.object(actions, "guarded", return_value={"body": "reply text"}):
            actions.reply({"message_id": mid, "body": "reply text"}, api=fake_api)
        self.assertEqual(held, {"GET": (True, True), "POST": (True, True)})
        self.assertFalse(self.lock_is_held("mail-ingest") or self.lock_is_held("mail-send"))

    def test_mark_and_contacts_writes_wait_for_mail_send(self):
        actions.contacts_add("friend@example.com", "collaborator", None)
        real_lock = hand.lock
        writes = {
            "mark": lambda: inbox.mark("<m1@x>", "held"),
            "contacts_add": lambda: actions.contacts_add("new@example.com", "vendor", None),
            "contacts_remove": lambda: actions.contacts_remove("friend@example.com"),
        }
        with real_lock("mail-send"), \
             mock.patch.object(hand, "lock", side_effect=lambda name, timeout=0: real_lock(name, timeout=-1)):
            for name, write in writes.items():
                with self.subTest(write=name), self.assertRaisesRegex(hand.HandError, "waiting for the mail-send lock"):
                    write()
        self.assertEqual([c["email"] for c in actions.contacts_list()["contacts"]], ["friend@example.com"])


if __name__ == "__main__":
    unittest.main()
