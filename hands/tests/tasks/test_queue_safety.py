"""Safety and edge-case regression tests for teeny_hands.tasks.queue."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
TESTS_ROOT = HERE.parent
LIB = TESTS_ROOT.parent / "lib"
for p in (str(LIB), str(TESTS_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from teeny_hands import desk as _desk  # noqa: E402
from teeny_hands import hand  # noqa: E402
from teeny_hands.tasks import queue  # noqa: E402

REPO = HERE.parents[2]
T0 = 1_789_369_200.0
PNG_A = b"\x89PNG\r\n\x1a\n" + b"A" * 32
PNG_B = b"\x89PNG\r\n\x1a\n" + b"B" * 32


class QueueSafetyBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "deploy").mkdir()
        shutil.copy(REPO / "deploy" / "browser-allow.txt", self.root / "deploy" / "browser-allow.txt")
        shutil.copy(REPO / "deploy" / "browser-deny.txt", self.root / "deploy" / "browser-deny.txt")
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

    def add_task(self, **more):
        body = {
            "goal": "check the page",
            "start_url": "https://github.com/tiny-terminal",
            "done_when": "checked",
            **more,
        }
        return queue.add(body, source="operator")


class UnreportedRunSafetyTest(QueueSafetyBase):
    def test_integer_job_id_and_mixed_seq_and_nonfinite_started_ms(self):
        class FakeStore:
            Unavailable = RuntimeError

            def jobs(self):
                return [{"id": 42, "name": queue.OPERATOR_JOB}]

            def runs(self):
                return [
                    # Non-finite and bool started_ms must be ignored, not match >= since_ms.
                    {"job_id": 42, "seq": 999, "started_ms": float("inf"), "finished_ms": 1, "output": "inf"},
                    {"job_id": 42, "seq": 998, "started_ms": True, "finished_ms": 1, "output": "bool"},
                    {"job_id": 42, "seq": "2", "started_ms": int((T0 + 10) * 1000), "finished_ms": 1, "output": "older"},
                    {"job_id": 42, "seq": 10, "started_ms": int((T0 + 20) * 1000), "finished_ms": 1, "output": "newest"},
                ]

        with mock.patch.object(_desk, "_cron_store", return_value=FakeStore()):
            self.assertEqual(queue._unreported_run(T0), "newest")


class RedditAutoFailAndScreenshotsTest(QueueSafetyBase):
    def test_abandoned_reddit_task_settles_ledger_and_keeps_earlier_screenshots(self):
        tid = queue.add(
            {
                "kind": "reddit_comment",
                "goal": "post reply",
                "start_url": "https://old.reddit.com/r/python/comments/abc/test/",
                "done_when": "posted",
            },
            source="reddit",
        )["task_id"]
        queue.next_task()
        # First attempt took a picture, then went stale.
        captures = self.root / "state" / "browser" / "screenshots"
        captures.mkdir(parents=True)
        first_pic = captures / "1789369260000-000001.png"
        first_pic.write_bytes(PNG_A)
        os.utime(first_pic, (T0 + 60, T0 + 60))

        os.environ["TEENY_NOW"] = str(T0 + queue.STALE_CLAIM_SECONDS + 1)
        reclaimed = queue.next_task()["task"]
        self.assertEqual(reclaimed["task_id"], tid)

        # Second attempt takes no new pictures and goes stale -> fails.
        settled_calls = []
        os.environ["TEENY_NOW"] = str(T0 + 2 * queue.STALE_CLAIM_SECONDS + 2)
        with mock.patch.object(
            queue,
            "_reddit_settle",
            side_effect=lambda task_id, outcome, notes, report: (
                settled_calls.append((task_id, outcome, notes, report)) or {"settled": True}
            ),
        ):
            out = queue.next_task()
        self.assertIsNone(out["task"])
        self.assertEqual(len(settled_calls), 1)
        self.assertEqual(settled_calls[0][:2], (tid, "failed"))
        failed = queue.listing("failed")["tasks"][0]
        self.assertEqual(failed["screenshots"], [f"state/media/tasks/{tid}/page-1789369260000-000001.png"])


class DeniedSignupAtomicityTest(QueueSafetyBase):
    def test_denied_signup_does_not_mark_task_ok_or_wipe_browser_pictures(self):
        tid = self.add_task(
            kind="signup",
            goal="sign up on example.org",
            start_url="https://example.org/signup",
        )["task_id"]
        queue.next_task()
        captures = self.root / "state" / "browser" / "screenshots"
        captures.mkdir(parents=True)
        pic = captures / "1789369260000-000001.png"
        pic.write_bytes(PNG_A)
        os.utime(pic, (T0 + 60, T0 + 60))

        # Site is added to deny list after the task was queued.
        deny = self.root / "deploy" / "browser-deny.txt"
        deny.write_text(deny.read_text() + "\nexample.org\n")

        with self.assertRaises(hand.Refused) as caught:
            queue.done({"task_id": tid, "outcome": "ok", "notes": "signed up", "account": {"handle": "teeny"}})
        self.assertEqual(caught.exception.detail["rule"], "denied")
        # Task must remain claimed (not committed as ok) and captures untouched.
        row = queue.listing()["tasks"][0]
        self.assertEqual(row["status"], "claimed")
        self.assertTrue(pic.exists())
        self.assertEqual(queue.accounts()["accounts"], [])


class ScreenshotCollisionAndValidationTest(QueueSafetyBase):
    def test_duplicate_basenames_do_not_overwrite_and_nul_path_is_rejected(self):
        tid = self.add_task()["task_id"]
        queue.next_task()
        d1 = self.root / "state" / "browser" / "run1"
        d2 = self.root / "state" / "browser" / "run2"
        d1.mkdir(parents=True)
        d2.mkdir(parents=True)
        (d1 / "shot.png").write_bytes(PNG_A)
        (d2 / "shot.png").write_bytes(PNG_B)

        with self.assertRaises(hand.HandError):
            queue.done({"task_id": tid, "outcome": "ok", "notes": "bad", "screenshots": ["state/browser/run1/shot\x00.png"]})

        out = queue.done(
            {
                "task_id": tid,
                "outcome": "ok",
                "notes": "two shots",
                "screenshots": ["state/browser/run1/shot.png", "state/browser/run2/shot.png"],
            }
        )
        self.assertEqual(len(out["screenshots"]), 2)
        self.assertEqual(len(set(out["screenshots"])), 2)
        self.assertEqual((self.root / out["screenshots"][0]).read_bytes(), PNG_A)
        self.assertEqual((self.root / out["screenshots"][1]).read_bytes(), PNG_B)


class MalformedRowAndValidationTest(QueueSafetyBase):
    def test_corrupt_screenshots_json_does_not_crash_listing_or_next_task(self):
        bad_id = self.add_task(goal="corrupt")["task_id"]
        conn = queue.db()
        try:
            conn.execute("UPDATE browser_tasks SET screenshots = '{not-json' WHERE id = ?", (bad_id,))
            conn.commit()
        finally:
            conn.close()
        listed = queue.listing()["tasks"]
        self.assertEqual(listed[0]["screenshots"], [])
        offer = queue.next_task()["task"]
        self.assertEqual(offer["task_id"], bad_id)

    def test_code_wait_handles_nonfinite_asked_at_and_clears_on_resume(self):
        tid = self.add_task()["task_id"]
        queue.next_task()
        queue.done({"task_id": tid, "outcome": "needs_code", "notes": "waiting", "code_from": "example.com"})
        conn = queue.db()
        try:
            conn.execute("UPDATE browser_tasks SET code_asked_at = 'nan' WHERE id = ?", (tid,))
            conn.commit()
        finally:
            conn.close()
        with mock.patch.object(queue, "_mail_codes", return_value={"found": [{"code": "123456"}]}):
            offer = queue.next_task()["task"]
        self.assertEqual(offer["task_id"], tid)
        self.assertEqual(offer["mail_codes"], [{"code": "123456"}])
        conn = queue.db()
        try:
            row = conn.execute("SELECT code_from, code_asked_at FROM browser_tasks WHERE id = ?", (tid,)).fetchone()
        finally:
            conn.close()
        self.assertIsNone(row["code_from"])
        self.assertIsNone(row["code_asked_at"])

    def test_listing_limit_and_add_invalid_kind_validation(self):
        self.add_task()
        for bad_limit in (0, -1, True, False, "5", 1 << 63):
            with self.subTest(limit=bad_limit), self.assertRaises(hand.HandError):
                queue.listing(limit=bad_limit)
        for bad_kind in ("", 0, False):
            with self.subTest(kind=bad_kind), self.assertRaises(hand.HandError):
                self.add_task(kind=bad_kind)


class ConcurrentLockSerializationTest(QueueSafetyBase):
    def test_done_and_next_task_do_not_overlap_inside_captured(self):
        tid = self.add_task(goal="overlap")["task_id"]
        queue.next_task()
        # Advance clock past stale cutoff so next_task() will try to reclaim and call _captured() too.
        os.environ["TEENY_NOW"] = str(T0 + queue.STALE_CLAIM_SECONDS + 10)
        captures = self.root / "state" / "browser" / "screenshots"
        captures.mkdir(parents=True)
        pic = captures / "1789369260000-000001.png"
        pic.write_bytes(PNG_A)
        os.utime(pic, (T0 + 60, T0 + 60))

        entered = threading.Event()
        release = threading.Event()
        concurrent_overlap = []
        active_in_captured = []
        guard = threading.Lock()
        real_captured = queue._captured

        def wrapped_captured(task_id, since, room):
            with guard:
                if active_in_captured:
                    concurrent_overlap.append(True)
                active_in_captured.append(threading.get_ident())
            try:
                if not entered.is_set():
                    entered.set()
                    release.wait(timeout=5.0)
                return real_captured(task_id, since, room)
            finally:
                with guard:
                    active_in_captured.remove(threading.get_ident())

        done_result = {}
        next_result = {}
        errors = []

        def run_done():
            try:
                done_result["out"] = queue.done({"task_id": tid, "outcome": "ok", "notes": "finished"})
            except BaseException as exc:
                errors.append(("done", exc))

        def run_next():
            try:
                next_result["out"] = queue.next_task()
            except BaseException as exc:
                errors.append(("next", exc))

        with mock.patch.object(queue, "_captured", side_effect=wrapped_captured):
            t_done = threading.Thread(target=run_done)
            t_done.start()
            self.assertTrue(entered.wait(timeout=5.0))
            t_next = threading.Thread(target=run_next)
            t_next.start()
            # While done() holds hand.lock("tasks-queue") inside _captured(), next_task() must wait.
            t_next.join(timeout=0.25)
            self.assertTrue(t_next.is_alive(), "next_task() did not wait for done() to release tasks-queue lock")
            release.set()
            t_done.join(timeout=5.0)
            t_next.join(timeout=5.0)

        self.assertEqual(errors, [])
        self.assertEqual(concurrent_overlap, [])
        self.assertEqual(done_result["out"]["status"], "ok")
        self.assertEqual(done_result["out"]["screenshots"], [f"state/media/tasks/{tid}/page-1789369260000-000001.png"])
        self.assertIsNone(next_result["out"]["task"])


if __name__ == "__main__":
    unittest.main()
