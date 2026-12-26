"""Safety and edge-case regression tests for teeny_hands.requests."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "lib"
for p in (str(LIB), str(HERE)):
    if p not in sys.path:
        sys.path.insert(0, p)

from teeny_hands import hand, mind_home, requests, stimuli  # noqa: E402

T0 = 1_789_369_200.0


class RequestsSafetyBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        os.environ.pop("DRY_RUN", None)
        hand._ENV_CACHE = None

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def add_req(self, source_id: str = "101", text: str = "can you build me a small cli?") -> int:
        requests.record("x:mentions", source_id, "fren", text)
        return requests.ask("x:mentions", source_id, "fren", text)


class PickAtomicityTest(RequestsSafetyBase):
    def test_pick_uses_single_transaction_for_check_and_update(self):
        rid = self.add_req("1")
        tx_count = 0
        real_tx = hand.transaction

        def counting_tx(conn):
            nonlocal tx_count
            tx_count += 1
            return real_tx(conn)

        with mock.patch.object(hand, "transaction", side_effect=counting_tx):
            out = requests.pick({"id": rid, "reason": "single tx"})
        self.assertEqual(out["status"], "picked")
        self.assertEqual(tx_count, 1)


class ResetClearsOutcomeMetadataTest(RequestsSafetyBase):
    def test_reset_clears_pr_outcome_at_and_told_at(self):
        rid = self.add_req("2")
        with mock.patch.object(stimuli, "add", side_effect=OSError("disk full")):
            out = requests.outcome(rid, "in_pr", "opened", pr=42, by="broker")
        self.assertFalse(out["told"])
        requests.reset(rid, "starting over")
        got = requests.get(rid)["request"]
        self.assertEqual(got["status"], "pending")
        self.assertNotIn("pr", got)
        self.assertNotIn("outcome_at", got)
        self.assertNotIn("told_at", got)
        # Reset request must not linger in tell_owed or inherit old PR #42.
        self.assertEqual(requests.tell_owed(), [])
        declined = requests.outcome(rid, "declined", "not needed")
        self.assertNotIn("pr", declined)
        self.assertNotIn("pr", requests.get(rid)["request"])


class IdAndPrParsingSafetyTest(RequestsSafetyBase):
    def test_unicode_digits_and_int64_overflow_raise_hand_error(self):
        rid = self.add_req("3")
        for bad_id in ("²", "٣", 0, -1, True, 1 << 63, str(1 << 63), "1" * 5000, "0" * 5000):
            with self.subTest(bad_id=bad_id), self.assertRaises(hand.HandError):
                requests.pick({"id": bad_id, "reason": "bad"})
        for bad_pr in ("²", "#²", 0, -5, True, 1 << 63, f"#{1 << 63}", "1" * 5000, "#" + "1" * 5000):
            with self.subTest(bad_pr=bad_pr), self.assertRaises(hand.HandError):
                requests.outcome(rid, "in_pr", "bad pr", pr=bad_pr)
        for bad_direct in (0, -1, True, False, 1 << 63):
            with self.subTest(bad_direct=bad_direct):
                with self.assertRaises(hand.HandError):
                    requests.get(bad_direct)
                with self.assertRaises(hand.HandError):
                    requests.mark(bad_direct, "skipped")
                with self.assertRaises(hand.HandError):
                    requests.reset(bad_direct)
                with self.assertRaises(hand.HandError):
                    requests.release_pr(bad_direct, "why")

    def test_x_mentions_link_rejects_unicode_digits(self):
        path = Path(requests.note_for_mind("x:mentions", "²", "fren", "build me a tool"))
        self.assertNotIn("https://x.com/i/status/", path.read_text())


class CrlfRequestOfTest(RequestsSafetyBase):
    def test_request_of_handles_crlf_headers_and_ignores_body(self):
        self.assertEqual(requests.request_of("from: x\r\nrequest: 7\r\n\r\nbody\r\nrequest: 99\r\n"), 7)
        self.assertIsNone(requests.request_of("from: x\r\n\r\n\nrequest: 99\n"))
        self.assertIsNone(requests.request_of("from: x\nrequest: 99999999999999999999\n\nbody"))


class TellRaceAndErrorSafetyTest(RequestsSafetyBase):
    def test_tell_catches_oserror_and_does_not_stamp_stale_outcome(self):
        rid = self.add_req("4")
        with mock.patch.object(stimuli, "add", side_effect=OSError("disk full")):
            out = requests.outcome(rid, "declined", "temporary io failure")
        self.assertFalse(out["told"])
        self.assertNotIn("told_at", requests.get(rid)["request"])

        # Simulate a concurrent newer outcome arriving while stimuli.add runs.
        def supersede(*args, **kwargs):
            conn = requests._db()
            try:
                with hand.transaction(conn):
                    conn.execute(
                        "UPDATE build_requests SET status = 'in_pr', pr = 55, outcome_at = ?, told_at = NULL"
                        " WHERE id = ?",
                        (T0 + 10, rid),
                    )
            finally:
                conn.close()

        with mock.patch.object(stimuli, "add", side_effect=supersede):
            self.assertFalse(requests.tell(rid))
        # Newer outcome must still have told_at=None so tell_owed delivers it.
        self.assertNotIn("told_at", requests.get(rid)["request"])
        self.assertEqual(requests.tell_owed(), [rid])

    def test_self_note_marks_failed_on_oserror(self):
        with mock.patch.object(mind_home, "write", side_effect=OSError("disk full")):
            with self.assertRaises(hand.HandError):
                requests.self_note({"text": "improve retries"})
        rows = requests.listing()["requests"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "failed")


class ListingAndWindowValidationTest(RequestsSafetyBase):
    def test_empty_status_invalid_limit_and_nonfinite_windows_raise_hand_error(self):
        self.add_req("5")
        with self.assertRaises(hand.HandError):
            requests.listing(status="")
        for bad_limit in (0, -1, True, False, "10", 1 << 63):
            with self.subTest(limit=bad_limit), self.assertRaises(hand.HandError):
                requests.listing(limit=bad_limit)
        for bad_window in (float("nan"), float("inf"), float("-inf"), -1.0, True, 10**400):
            with self.subTest(window=bad_window):
                with self.assertRaises(hand.HandError):
                    requests.waiting(bad_window)
                with self.assertRaises(hand.HandError):
                    requests.workarounds(bad_window)
                with self.assertRaises(hand.HandError):
                    requests.sweep(bad_window)
        for bad_since in (float("nan"), float("inf"), float("-inf"), True, 10**400, -(10**400)):
            with self.subTest(since=bad_since):
                with self.assertRaises(hand.HandError):
                    requests.filed_since("x:mentions", bad_since)
                with self.assertRaises(hand.HandError):
                    requests.settled_since(bad_since)


class NotificationIdentityTest(RequestsSafetyBase):
    def told(self, rid: int, status: str = "declined") -> list[dict]:
        return [r for r in stimuli.pending() if r["payload"].get("request") == rid and r["payload"].get("status") == status]

    def test_declined_again_after_a_reset_is_told_again(self):
        rid = self.add_req("dm-77", "please add widget")
        real_add, added = stimuli.add, []

        def spy_add(*args, **kwargs):
            added.append(real_add(*args, **kwargs))
            return added[-1]

        with mock.patch.object(stimuli, "add", side_effect=spy_add):
            self.assertTrue(requests.outcome(rid, "declined", "first reason", by="mind")["told"])
            requests.outcome(rid, "in_pr", "opened pr", pr=42, by="broker")
            requests.reset(rid, "try again")
            self.assertTrue(requests.outcome(rid, "declined", "revised reason after reset", by="mind")["told"])
        self.assertEqual(added, [True, True, True])  # False is a key the inbox already had
        first, second = self.told(rid)
        self.assertNotEqual(first["ref"], second["ref"])
        self.assertNotIn("pr", second["payload"])
        self.assertIn("first reason", first["text"])
        self.assertIn("revised reason after reset", second["text"])

    def test_a_revised_reason_with_the_same_status_is_told(self):
        rid = self.add_req("dm-78")
        requests.outcome(rid, "declined", "first reason", by="mind")
        requests.outcome(rid, "declined", "better reason", by="mind")
        self.assertEqual(len({r["ref"] for r in self.told(rid)}), 2)

    def test_a_retry_of_one_outcome_keeps_its_key(self):
        rid = self.add_req("dm-79")
        requests.outcome(rid, "declined", "the reason", by="mind")
        self.assertTrue(requests.tell(rid))
        self.assertEqual(len(self.told(rid)), 1)

    def test_an_outcome_recorded_while_telling_the_last_one_is_still_told(self):
        rid = self.add_req("dm-80")
        requests._settle(rid, "declined", "older reason")
        real_db, raced = requests._db, []

        class RacingConn:
            """Records a newer outcome right after tell()'s first read."""

            def __init__(self, inner):
                self.inner = inner

            def execute(self, sql, *args):
                got = self.inner.execute(sql, *args)
                if raced:
                    return got
                raced.append(True)
                row = got.fetchone()
                os.environ["TEENY_NOW"] = str(T0 + 5)
                requests._settle(rid, "declined", "newer reason")
                return mock.Mock(fetchone=lambda: row)

            def __getattr__(self, name):
                return getattr(self.inner, name)

        with mock.patch.object(requests, "_db", side_effect=lambda: real_db() if raced else RacingConn(real_db())):
            self.assertFalse(requests.tell(rid))
        self.assertEqual(requests.tell_owed(), [rid])
        texts = [r["text"] for r in self.told(rid)]
        self.assertEqual(len(texts), 2)
        self.assertIn("newer reason", texts[1])


if __name__ == "__main__":
    unittest.main()
