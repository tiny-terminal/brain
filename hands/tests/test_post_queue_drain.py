"""Tests for home/tools/post-queue/run.py `drain` and `pause-status`
(issue #1336).

The tool is loaded from source, never imported as a module: its folder name
has a dash. Every test runs the real command entry point against a queue in
a temporary directory, with an explicit --now so no test depends on the
clock. The broker is stood in for: `post_queue._call_do` is replaced with a
fake that answers with scripted broker JSON and records its calls, so no
test reaches `$TEENY_CLI`.
"""
from __future__ import annotations

import contextlib
import datetime
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "home" / "tools" / "post-queue" / "run.py"
BRAIN = REPO / "brain"

sys.path.insert(0, str(REPO / "bin" / "lib"))

import cron_policy  # noqa: E402

_spec = importlib.util.spec_from_file_location("post_queue", TOOL)
post_queue = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(post_queue)

T0 = "2026-12-03T06:00:00Z"
T1 = "2026-12-03T07:00:00Z"
T2 = "2026-12-03T12:00:00Z"
PAST = "2026-12-03T05:00:00Z"

MIND_LINE = ('Stage X: `python3 -I repo/home/tools/post-queue/run.py add REF`; '
             'drain sends, no retry wake. Paused<next_try: skip X.')


def epoch(iso):
    return datetime.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def ok_answer(post_id="987654321"):
    return 0, {"status": "ok", "exit": 0,
               "result": {"ok": True, "id": post_id, "kind": "post", "text": "hello"}}


def refused_answer(rule, **detail):
    result = {"ok": False, "refused": rule, "rule": rule}
    result.update(detail)
    return 2, {"status": "refused", "exit": 2, "result": result, "reason": rule}


class FakeDo:
    """A stand-in for the broker: scripted answers, and every call kept."""

    def __init__(self, answers):
        self.calls = []
        self.answers = list(answers)

    def __call__(self, cli, body, timeout=None):
        self.calls.append(body)
        if not self.answers:
            raise AssertionError("drain made a do call it should not have made")
        item = self.answers.pop(0)
        if isinstance(item, BaseException):
            raise item
        if len(item) == 3 and item[2] == "raw":
            return item[0], item[1]
        code, answer = item
        return code, json.dumps(answer)


class DrainTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.home = base / "home"
        (self.home / "notes").mkdir(parents=True)
        self.queue = str(base / "post-queue.jsonl")
        self.pause_file = str(base / "x-pause.json")
        self.lock_file = str(base / "drain.lock")
        self._saved_env = {}
        for name, value in (("POST_QUEUE_HOME", str(self.home)),
                            ("POST_QUEUE_PAUSE_FILE", self.pause_file),
                            ("POST_QUEUE_DRAIN_LOCK", self.lock_file)):
            self._saved_env[name] = os.environ.get(name)
            os.environ[name] = value
        self._saved_env["TEENY_CLI"] = os.environ.pop("TEENY_CLI", None)
        self._old_call_do = post_queue._call_do

    def tearDown(self):
        post_queue._call_do = self._old_call_do
        for name, value in self._saved_env.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        self.tmp.cleanup()

    def run_tool(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = post_queue.main(["--queue", self.queue, *argv])
        text = out.getvalue()
        return code, json.loads(text) if text.strip() else None, err.getvalue()

    def run_drain(self, fake, now=T1):
        post_queue._call_do = fake
        return self.run_tool("drain", "--now", now)

    def write_draft(self, name, text="hello world"):
        (self.home / "notes" / name).write_text(text + "\n", encoding="utf-8")
        return f"notes/{name}"

    def add(self, ref, priority="0", now=T0, kind=None):
        argv = ["add", ref, priority]
        if kind is not None:
            argv += ["--kind", kind]
        argv += ["--now", now]
        code, data, _ = self.run_tool(*argv)
        self.assertEqual(code, 0, data)
        return data["entry"]

    def write_pause(self, state):
        Path(self.pause_file).write_text(json.dumps(state), encoding="utf-8")

    def read_pause(self):
        return json.loads(Path(self.pause_file).read_text(encoding="utf-8"))

    def entries(self):
        return post_queue.load_queue(self.queue)

    # --- the pause -----------------------------------------------------------

    def test_paused_skip_makes_no_do_call(self):
        entry = self.add(self.write_draft("draft.md"))
        self.write_pause({"paused": True, "next_try": epoch(T2),
                          "seen_at": epoch(T1), "rule": "x_paused",
                          "source": "refusal"})
        fake = FakeDo([])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 0, err)
        self.assertEqual(data, {"left": 1, "next_try": epoch(T2), "ok": True,
                                "paused": True, "reconcile": [],
                                "refused": None, "sent": 0,
                                "skipped": "x_paused"})
        self.assertEqual(fake.calls, [])
        self.assertEqual(self.entries()[0]["status"], "queued")
        self.assertEqual(self.read_pause()["next_try"], epoch(T2))

    def test_x_paused_refusal_writes_the_refusals_next_try(self):
        entry = self.add(self.write_draft("draft.md"))
        fake = FakeDo([refused_answer("x_paused", status=402, next_at=T2,
                                      wait_seconds=18000.0)])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 0, err)
        self.assertEqual(data["sent"], 0)
        self.assertEqual(data["refused"], "x_paused")
        self.assertTrue(data["paused"])
        self.assertEqual(data["next_try"], epoch(T2))
        self.assertEqual(len(fake.calls), 1)
        stored = self.entries()[0]
        self.assertEqual(stored["status"], "queued")
        self.assertEqual(stored["refusals"][-1]["reason"], "x_paused")
        self.assertEqual(stored["events"][-1]["result"], "refused")
        self.assertNotIn("claimed_at", stored)
        pause = self.read_pause()
        self.assertEqual(pause, {"next_try": epoch(T2), "paused": True,
                                 "rule": "x_paused", "seen_at": epoch(T1),
                                 "source": "refusal"})

    def test_success_after_a_pause_sends_and_clears_it(self):
        entry = self.add(self.write_draft("draft.md"))
        self.write_pause({"paused": True, "next_try": epoch(T0),
                          "seen_at": epoch(T0), "rule": "x_paused",
                          "source": "refusal"})
        fake = FakeDo([ok_answer()])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 0, err)
        self.assertEqual(data["sent"], 1)
        self.assertFalse(data["paused"])
        self.assertIsNone(data["next_try"])
        stored = self.entries()[0]
        self.assertEqual(stored["status"], "sent")
        self.assertEqual(stored["events"][-1]["result"], "posted")
        pause = self.read_pause()
        self.assertFalse(pause["paused"])
        self.assertIsNone(pause["next_try"])
        self.assertIsNone(pause["rule"])
        self.assertIsNone(pause["source"])

    def test_x_paused_refusal_without_a_usable_next_try_uses_one_interval(self):
        # No next-try, a non-numeric one, or one in the past: now + 900,
        # with source `interval`.
        cases = [
            {},
            {"next_at": "not-a-time"},
            {"next_at": PAST},
            {"next_at": epoch(PAST)},
        ]
        for detail in cases:
            with self.subTest(detail=detail):
                entry = self.add(self.write_draft("draft.md"))
                fake = FakeDo([refused_answer("x_paused", status=402, **detail)])
                code, data, err = self.run_drain(fake)
                self.assertEqual(code, 0, err)
                self.assertEqual(data["refused"], "x_paused")
                self.assertEqual(data["next_try"], epoch(T1) + 900)
                pause = self.read_pause()
                self.assertEqual(pause["next_try"], epoch(T1) + 900)
                self.assertEqual(pause["source"], "interval")
                self.assertEqual(self.entries()[0]["status"], "queued")
                Path(self.queue).unlink()
                Path(self.pause_file).unlink()

    # --- one post, and the entry's fate --------------------------------------

    def test_one_drain_sends_at_most_one_post(self):
        for name in ("one.md", "two.md", "three.md"):
            self.add(self.write_draft(name))
        fake = FakeDo([ok_answer()])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(data["sent"], 1)
        self.assertEqual(data["left"], 2)
        self.assertEqual([e["status"] for e in self.entries()].count("sent"), 1)
        self.assertEqual(fake.calls[0]["do"], "post_x")

    def test_missing_pause_file_is_not_paused_and_is_written_after_the_do(self):
        entry = self.add(self.write_draft("draft.md"))
        self.assertFalse(Path(self.pause_file).exists())
        fake = FakeDo([ok_answer()])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 0, err)
        self.assertEqual(data["sent"], 1)
        pause = self.read_pause()
        self.assertFalse(pause["paused"])
        self.assertEqual(pause["seen_at"], epoch(T1))

    def test_corrupt_pause_file_is_set_aside_and_exits_2(self):
        entry = self.add(self.write_draft("draft.md"))
        Path(self.pause_file).write_text("{not json", encoding="utf-8")
        fake = FakeDo([ok_answer()])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 2, err)
        self.assertEqual(data["sent"], 1)
        self.assertTrue(Path(self.pause_file + ".bad").exists())
        self.assertFalse(self.read_pause()["paused"])

    def test_empty_queue_makes_no_do_call(self):
        fake = FakeDo([])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 0, err)
        self.assertEqual(data, {"left": 0, "next_try": None, "ok": True,
                                "paused": False, "reconcile": [],
                                "refused": None, "sent": 0})
        self.assertEqual(fake.calls, [])

    def test_second_drain_at_once_is_skipped_locked(self):
        entry = self.add(self.write_draft("draft.md"))
        import fcntl
        fd = os.open(self.lock_file, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fake = FakeDo([])
            code, data, err = self.run_drain(fake)
        finally:
            os.close(fd)
        self.assertEqual(code, 0, err)
        self.assertEqual(data, {"ok": True, "skipped": "locked"})
        self.assertEqual(fake.calls, [])
        self.assertEqual(self.entries()[0]["status"], "queued")

    # --- the do call failing --------------------------------------------------

    def test_do_timeout_keeps_the_entry_queued_and_exits_1(self):
        entry = self.add(self.write_draft("draft.md"))
        fake = FakeDo([subprocess.TimeoutExpired("do", 180)])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 1)
        self.assertEqual(data["sent"], 0)
        self.assertEqual(self.entries()[0]["status"], "queued")
        self.assertFalse(Path(self.pause_file).exists())
        self.assertIn("timed out", err)

    def test_do_error_with_a_hand_result_keeps_the_outcome_unknown(self):
        # A hand ran and errored: the post may have gone out, so the claim
        # stays and the entry leaves automatic selection.
        entry = self.add(self.write_draft("draft.md"))
        fake = FakeDo([(1, {"status": "error", "exit": 1,
                            "result": {"ok": False, "error": "boom"},
                            "error": "boom"})])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 1)
        self.assertEqual(data["sent"], 0)
        stored = self.entries()[0]
        self.assertEqual(stored["status"], "queued")
        self.assertIn("claimed_at", stored)
        self.assertIn("unknown_at", stored)
        self.assertFalse(Path(self.pause_file).exists())

    def test_broker_unreachable_clears_the_claim_and_stays_due(self):
        # The broker client's own answer when it never reached a hand
        # (bin/lib/broker_client.py): status error, no result. Nothing was
        # sent, so the entry must not quietly leave the queue while the
        # spine is down; the next slot retries it.
        entry = self.add(self.write_draft("draft.md"))
        fake = FakeDo([(1, {"status": "error",
                            "error": "the broker is not answering at "
                                     "http://127.0.0.1:9/do: [Errno 111] "
                                     "Connection refused"})])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 1)
        self.assertEqual(data["sent"], 0)
        stored = self.entries()[0]
        self.assertEqual(stored["status"], "queued")
        self.assertNotIn("claimed_at", stored)
        self.assertNotIn("unknown_at", stored)
        self.assertIn("could not reach the broker", err)
        # Still due: the next drain sends it.
        fake = FakeDo([ok_answer()])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 0, err)
        self.assertEqual(data["sent"], 1)

    def test_unreadable_do_answer_keeps_the_entry_queued_and_exits_1(self):
        entry = self.add(self.write_draft("draft.md"))
        fake = FakeDo([(0, "this is not json", "raw")])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 1)
        self.assertEqual(data["sent"], 0)
        self.assertEqual(self.entries()[0]["status"], "queued")

    def test_unwritable_pause_file_records_the_post_and_exits_1(self):
        entry = self.add(self.write_draft("draft.md"))
        Path(self.pause_file).mkdir()  # a directory, not a file: no write
        fake = FakeDo([ok_answer()])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 1)
        self.assertEqual(data["sent"], 1)
        self.assertEqual(self.entries()[0]["status"], "sent")
        self.assertIn("cannot write", err)

    # --- refusals --------------------------------------------------------------

    def test_gap_cap_voice_refusals_follow_the_existing_path(self):
        # The hand's daily-cap rule is `daily_cap`, not `cap`. A gap
        # refusal carries the next slot in `next_at`
        # (posting_rules._too_soon): the entry waits until then, not a
        # fixed 6 hours.
        cases = [
            ("gap", "gap", {"status": "queued", "next_try": "2026-12-03T11:30:00Z"},
             {"next_at": "2026-12-03T11:30:00Z"}),
            ("daily_cap", "cap", {"status": "waiting", "next_try": "2026-12-04T00:00:00Z"},
             {}),
            ("voice", "voice", {"status": "needs-rewrite", "next_try": None},
             {}),
        ]
        for rule, reason, want, detail in cases:
            with self.subTest(rule=rule):
                entry = self.add(self.write_draft("draft.md"))
                fake = FakeDo([refused_answer(rule, **detail)])
                code, data, err = self.run_drain(fake)
                self.assertEqual(code, 0, err)
                self.assertEqual(data["sent"], 0)
                self.assertEqual(data["refused"], reason)
                self.assertFalse(data["paused"])
                stored = self.entries()[0]
                self.assertEqual(stored["status"], want["status"])
                self.assertEqual(stored["next_try"], want["next_try"])
                if rule == "gap":
                    self.assertEqual(data["next_try"],
                                     epoch("2026-12-03T11:30:00Z"))
                self.assertFalse(Path(self.pause_file).exists())
                Path(self.queue).unlink()

    def test_gap_refusal_without_a_usable_next_at_retries_in_six_hours(self):
        entry = self.add(self.write_draft("draft.md"))
        fake = FakeDo([refused_answer("gap", next_at="not a time")])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 0, err)
        self.assertEqual(data["refused"], "gap")
        stored = self.entries()[0]
        self.assertEqual(stored["status"], "queued")
        self.assertEqual(stored["next_try"], "2026-12-03T13:00:00Z")

    def test_gap_refusals_never_park_three_queued_entries(self):
        # A, B and C are queued and a post goes out at 07:00, so the
        # hand's 5-hour gap refuses each of them in turn for timing
        # alone. A posts at 12:00, B and C are refused again, B posts at
        # 17:00, and C's third gap refusal must not park it: nothing was
        # wrong with its text. It posts at 22:00.
        a = self.add(self.write_draft("a.md", "post A"), priority="3")
        b = self.add(self.write_draft("b.md", "post B"), priority="2")
        c = self.add(self.write_draft("c.md", "post C"), priority="1")
        slots = [
            ("2026-12-03T07:00:00Z",
             refused_answer("gap", next_at="2026-12-03T12:00:00Z")),
            ("2026-12-03T07:15:00Z",
             refused_answer("gap", next_at="2026-12-03T12:00:00Z")),
            ("2026-12-03T07:30:00Z",
             refused_answer("gap", next_at="2026-12-03T12:00:00Z")),
            ("2026-12-03T12:00:00Z", ok_answer("111")),
            ("2026-12-03T12:15:00Z",
             refused_answer("gap", next_at="2026-12-03T17:00:00Z")),
            ("2026-12-03T12:30:00Z",
             refused_answer("gap", next_at="2026-12-03T17:00:00Z")),
            ("2026-12-03T17:00:00Z", ok_answer("222")),
            ("2026-12-03T17:15:00Z",
             refused_answer("gap", next_at="2026-12-03T22:00:00Z")),
        ]
        fake = FakeDo([answer for _, answer in slots])
        for now, _ in slots:
            code, data, err = self.run_drain(fake, now=now)
            self.assertEqual(code, 0, err)
            for stored in self.entries():
                self.assertNotEqual(stored["status"], "parked", stored)
        self.assertEqual([call["text"] for call in fake.calls],
                         ["post A", "post B", "post C", "post A",
                          "post B", "post C", "post B", "post C"])
        stored = {e["id"]: e for e in self.entries()}
        self.assertEqual(stored[a["id"]]["status"], "sent")
        self.assertEqual(stored[b["id"]]["status"], "sent")
        self.assertEqual(stored[c["id"]]["status"], "queued")
        self.assertEqual(stored[c["id"]]["next_try"],
                         "2026-12-03T22:00:00Z")
        self.assertEqual([r["reason"] for r in stored[c["id"]]["refusals"]],
                         ["gap", "gap", "gap"])
        fake = FakeDo([ok_answer("333")])
        code, data, err = self.run_drain(fake, now="2026-12-03T22:00:00Z")
        self.assertEqual(code, 0, err)
        self.assertEqual(data["sent"], 1)
        stored = {e["id"]: e for e in self.entries()}
        self.assertEqual(stored[c["id"]]["status"], "sent")

    def test_unknown_refusal_rule_is_recorded_as_other(self):
        entry = self.add(self.write_draft("draft.md"))
        fake = FakeDo([refused_answer("length", length=500, limit=270)])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 0, err)
        self.assertEqual(data["refused"], "other")
        stored = self.entries()[0]
        self.assertEqual(stored["status"], "queued")
        self.assertIsNone(stored["next_try"])
        self.assertEqual(stored["refusals"][-1]["reason"], "other")
        self.assertFalse(Path(self.pause_file).exists())

    def test_held_refusal_parks_at_once_and_is_never_resent(self):
        # The guard's hold arrives with no rule; a held text is never sent
        # again, so one hold parks the entry instead of resending it at
        # the next two slots.
        entry = self.add(self.write_draft("draft.md"))
        fake = FakeDo([(2, {"status": "refused", "exit": 2,
                            "result": {"ok": False, "refused": "held",
                                       "category": "spam", "hold_id": 7},
                            "reason": "held"})])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 0, err)
        self.assertEqual(data["sent"], 0)
        self.assertEqual(data["refused"], "other")
        stored = self.entries()[0]
        self.assertEqual(stored["status"], "parked")
        self.assertIsNone(stored["next_try"])
        self.assertNotIn("claimed_at", stored)
        fake = FakeDo([])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 0, err)
        self.assertEqual(fake.calls, [])

    def test_judge_failed_hold_parks_and_no_rule_refusal_backs_off(self):
        # A judge_failed hold parks at once like any other hold: the
        # guard's rescreen owns retrying the held text and can publish it
        # itself, so the drain backing off and resending it hours later
        # could post the same text twice. The hold id stays on the entry
        # so the mind can find the hold. A refusal with no rule still
        # backs off, so it does not retry at the next slot.
        entry = self.add(self.write_draft("draft.md"))
        fake = FakeDo([(2, {"status": "refused", "exit": 2,
                            "result": {"ok": False, "refused": "held",
                                       "hold_id": 7,
                                       "judge_failed": True},
                            "reason": "held"})])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 0, err)
        stored = self.entries()[0]
        self.assertEqual(stored["status"], "parked")
        self.assertIsNone(stored["next_try"])
        self.assertEqual(stored["hold_id"], 7)
        self.assertNotIn("claimed_at", stored)
        fake = FakeDo([])
        code, data, err = self.run_drain(fake, now=T2)
        self.assertEqual(code, 0, err)
        self.assertEqual(fake.calls, [])
        Path(self.queue).unlink()
        entry = self.add(self.write_draft("draft.md"))
        fake = FakeDo([(2, {"status": "refused", "exit": 2,
                            "result": {"ok": False,
                                       "refused": "the hand said no"},
                            "reason": "no"})])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 0, err)
        stored = self.entries()[0]
        self.assertEqual(stored["status"], "queued")
        self.assertEqual(stored["next_try"], "2026-12-03T13:00:00Z")
        self.assertNotIn("claimed_at", stored)

    def test_studio_pitch_is_not_a_post(self):
        entry = self.add(self.write_draft("draft.md"))
        fake = FakeDo([(0, {"status": "ok", "exit": 0, "filed": "studio_pitch",
                            "result": {"ok": True, "added": True}})])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 0, err)
        self.assertEqual(data["sent"], 0)
        self.assertEqual(data["refused"], "studio_pitch")
        self.assertEqual(self.entries()[0]["status"], "queued")

    def test_dry_run_answer_is_not_a_post_and_backs_the_entry_off(self):
        # A dry_run is no defect in the draft, but leaving the entry due
        # would retry it every slot and block the queue behind it.
        entry = self.add(self.write_draft("draft.md"))
        fake = FakeDo([(0, {"status": "ok", "exit": 0,
                            "result": {"ok": True, "dry_run": True,
                                       "would_post": "hello", "kind": "post"}})])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 1)
        self.assertEqual(data["sent"], 0)
        stored = self.entries()[0]
        self.assertEqual(stored["status"], "queued")
        self.assertEqual(stored["next_try"], "2026-12-03T13:00:00Z")
        self.assertNotIn("claimed_at", stored)
        self.assertEqual(stored.get("refusal_count", 0), 0)

    # --- the staged post itself -------------------------------------------------

    def test_missing_ref_file_is_not_posted_and_is_backed_off(self):
        entry = self.add("notes/gone.md")
        fake = FakeDo([])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 1)
        self.assertEqual(data["sent"], 0)
        self.assertEqual(fake.calls, [])
        stored = self.entries()[0]
        self.assertEqual(stored["status"], "queued")
        self.assertEqual(stored["next_try"], "2026-12-03T13:00:00Z")
        self.assertEqual(stored["refusals"][-1]["reason"], "other")

    def test_unreadable_head_does_not_block_the_next_due_post(self):
        gone = self.add("notes/gone.md", priority="5")
        good = self.add(self.write_draft("good.md"))
        fake = FakeDo([ok_answer()])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 0, err)
        self.assertEqual(data["sent"], 1)
        self.assertEqual(len(fake.calls), 1)
        stored = {e["id"]: e for e in self.entries()}
        self.assertEqual(stored[good["id"]]["status"], "sent")
        self.assertEqual(stored[gone["id"]]["status"], "queued")
        self.assertEqual(stored[gone["id"]]["next_try"],
                         "2026-12-03T13:00:00Z")

    def test_links_refusal_takes_the_cap_path(self):
        # The hand's link budget is a not-today refusal: retry at the next
        # UTC day, never park after three 15-minute retries.
        entry = self.add(self.write_draft("draft.md"))
        fake = FakeDo([refused_answer("links")])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 0, err)
        self.assertEqual(data["refused"], "cap")
        stored = self.entries()[0]
        self.assertEqual(stored["status"], "waiting")
        self.assertEqual(stored["next_try"], "2026-12-04T00:00:00Z")
        self.assertNotIn("claimed_at", stored)

    def test_claimed_entry_is_skipped_by_next_while_posting(self):
        entry = self.add(self.write_draft("draft.md"))
        seen = {}
        def fake(cli, body, timeout=None):
            code, data, _ = self.run_tool("next", "--now", T1)
            seen["next"] = data
            return ok_answer()[0], json.dumps(ok_answer()[1])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 0, err)
        self.assertEqual(data["sent"], 1)
        self.assertIsNone(seen["next"]["entry"])
        self.assertNotIn("claimed_at", self.entries()[0])

    def test_unknown_outcome_is_never_resent_until_reconciled(self):
        entry = self.add(self.write_draft("draft.md"))
        fake = FakeDo([subprocess.TimeoutExpired("do", 180)])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 1)
        stored = self.entries()[0]
        self.assertEqual(stored["status"], "queued")
        self.assertIn("claimed_at", stored)
        self.assertIn("unknown_at", stored)
        # The next drain makes no do call for it, and `next` skips it.
        fake = FakeDo([])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 0, err)
        self.assertEqual(data["sent"], 0)
        self.assertEqual(fake.calls, [])
        code, data, _ = self.run_tool("next", "--now", T1)
        self.assertIsNone(data["entry"])
        # Reconciled as not posted: the claim clears and it is due again.
        code, data, _ = self.run_tool("refused", entry["id"], "--reason",
                                      "other", "--now", T1)
        self.assertEqual(code, 0, data)
        stored = self.entries()[0]
        self.assertNotIn("claimed_at", stored)
        self.assertNotIn("unknown_at", stored)
        code, data, _ = self.run_tool("next", "--now", T1)
        self.assertEqual(data["entry"]["id"], entry["id"])

    def test_unknown_outcome_is_listed_for_reconciliation_every_run(self):
        # The run that times out lists the entry, and so does every later
        # run (the cron receipt is overwritten each slot, so the listing
        # has to repeat) until the mind reconciles it.
        entry = self.add(self.write_draft("draft.md"))
        fake = FakeDo([subprocess.TimeoutExpired("do", 180)])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 1)
        self.assertEqual([w["id"] for w in data["reconcile"]],
                         [entry["id"]])
        self.assertEqual(data["reconcile"][0]["ref"], "notes/draft.md")
        self.assertIn("unknown_at", data["reconcile"][0])
        fake = FakeDo([])
        code, data, err = self.run_drain(fake, now=T2)
        self.assertEqual(code, 0, err)
        self.assertEqual(fake.calls, [])
        self.assertEqual([w["id"] for w in data["reconcile"]],
                         [entry["id"]])
        # Even a paused skip lists it: the pause does not reconcile it.
        self.write_pause({"paused": True,
                          "next_try": epoch("2026-12-03T13:00:00Z"),
                          "seen_at": epoch(T2), "rule": "x_paused",
                          "source": "refusal"})
        fake = FakeDo([])
        code, data, err = self.run_drain(fake, now=T2)
        self.assertEqual(code, 0, err)
        self.assertEqual(data["skipped"], "x_paused")
        self.assertEqual([w["id"] for w in data["reconcile"]],
                         [entry["id"]])
        Path(self.pause_file).unlink()
        code, data, _ = self.run_tool("sent", entry["id"], "--now", T2)
        self.assertEqual(code, 0, data)
        fake = FakeDo([])
        code, data, err = self.run_drain(fake, now=T2)
        self.assertEqual(code, 0, err)
        self.assertEqual(data["reconcile"], [])

    def test_stale_bare_claim_is_listed_but_a_young_one_is_not(self):
        # A run killed after claiming leaves claimed_at with no expiry.
        # Older than one drain interval it is listed for reconciliation
        # (never cleared blind: the broker may still have run it); a
        # young claim is a drain still in flight and is not listed.
        entry = self.add(self.write_draft("draft.md"))
        stored = post_queue.load_queue(self.queue)
        stored[0]["claimed_at"] = T0
        stored[0]["claim_id"] = "dead-run"
        post_queue.save_queue(self.queue, stored)
        fake = FakeDo([])
        code, data, err = self.run_drain(fake, now=T1)
        self.assertEqual(code, 0, err)
        self.assertEqual(fake.calls, [])
        self.assertEqual([w["id"] for w in data["reconcile"]],
                         [entry["id"]])
        self.assertIsNone(data["reconcile"][0]["unknown_at"])
        self.assertIn("claimed_at", self.entries()[0])
        stored = post_queue.load_queue(self.queue)
        stored[0]["claimed_at"] = T1
        post_queue.save_queue(self.queue, stored)
        fake = FakeDo([])
        code, data, err = self.run_drain(fake, now=T1)
        self.assertEqual(code, 0, err)
        self.assertEqual(data["reconcile"], [])

    def test_same_second_rival_claim_wins_and_no_do_call_is_made(self):
        # A second drain with a different lock file picks the same entry
        # in the same second and claims it first: the timestamp alone
        # cannot tell the claims apart, the unique claim id can.
        entry = self.add(self.write_draft("draft.md"))
        real_pick = post_queue._pick_due
        def pick_then_rival_claims(path, at):
            entries, picked = real_pick(path, at)
            rival = post_queue.load_queue(path)
            rival[0]["claimed_at"] = post_queue.fmt_time(at)
            rival[0]["claim_id"] = "rival-claim"
            post_queue.save_queue(path, rival)
            return entries, picked
        post_queue._pick_due = pick_then_rival_claims
        try:
            fake = FakeDo([])
            code, data, err = self.run_drain(fake)
        finally:
            post_queue._pick_due = real_pick
        self.assertEqual(code, 0, err)
        self.assertEqual(data["sent"], 0)
        self.assertEqual(fake.calls, [])
        self.assertEqual(self.entries()[0]["claim_id"], "rival-claim")

    def test_claim_rechecks_due_after_a_concurrent_refusal(self):
        # Another caller records a gap refusal between pick and claim:
        # the future next_try must stop this drain posting early.
        entry = self.add(self.write_draft("draft.md"))
        real_pick = post_queue._pick_due
        def pick_then_refused(path, at):
            entries, picked = real_pick(path, at)
            live = post_queue.load_queue(path)
            live[0]["next_try"] = "2026-12-03T13:00:00Z"
            post_queue.save_queue(path, live)
            return entries, picked
        post_queue._pick_due = pick_then_refused
        try:
            fake = FakeDo([])
            code, data, err = self.run_drain(fake)
        finally:
            post_queue._pick_due = real_pick
        self.assertEqual(code, 0, err)
        self.assertEqual(data["sent"], 0)
        self.assertEqual(fake.calls, [])
        self.assertNotIn("claimed_at", self.entries()[0])

    def test_expired_unknown_entry_reserves_its_ref_until_reconciled(self):
        # An unknown outcome that expires before reconciliation must not
        # let the same draft be queued again: it may already have posted.
        entry = self.add(self.write_draft("draft.md"))
        fake = FakeDo([subprocess.TimeoutExpired("do", 180)])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 1)
        stored = post_queue.load_queue(self.queue)
        stored[0]["status"] = "expired"
        post_queue.save_queue(self.queue, stored)
        code, data, _ = self.run_tool("add", "notes/draft.md", "0",
                                      "--now", T1)
        self.assertEqual(code, 0, data)
        self.assertTrue(data["already_queued"])
        self.assertEqual(len(self.entries()), 1)
        # Reconciled as not posted, even though expired: markers clear
        # and the reference can be queued again.
        code, data, _ = self.run_tool("refused", entry["id"], "--reason",
                                      "other", "--now", T1)
        self.assertEqual(code, 0, data)
        stored = self.entries()[0]
        self.assertEqual(stored["status"], "expired")
        self.assertNotIn("claimed_at", stored)
        self.assertNotIn("unknown_at", stored)
        code, data, _ = self.run_tool("add", "notes/draft.md", "0",
                                      "--now", T1)
        self.assertEqual(code, 0, data)
        self.assertFalse(data["already_queued"])

    def test_success_after_concurrent_expiry_still_records_the_post(self):
        entry = self.add(self.write_draft("draft.md"))
        def fake(cli, body, timeout=None):
            entries = post_queue.load_queue(self.queue)
            entries[0]["status"] = "expired"
            post_queue.save_queue(self.queue, entries)
            return ok_answer()[0], json.dumps(ok_answer()[1])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 0, err)
        self.assertEqual(data["sent"], 1)
        stored = self.entries()[0]
        self.assertEqual(stored["status"], "sent")
        self.assertEqual(stored["events"][-1]["result"], "posted")

    def test_ref_outside_the_home_is_not_posted(self):
        outside = Path(self.tmp.name) / "outside.md"
        outside.write_text("a secret, not a post\n", encoding="utf-8")
        entry = self.add("../outside.md")
        fake = FakeDo([])
        code, data, err = self.run_drain(fake)
        self.assertEqual(code, 1)
        self.assertEqual(data["sent"], 0)
        self.assertEqual(fake.calls, [])
        self.assertEqual(self.entries()[0]["status"], "queued")
        self.assertIn("escapes", err)

    # --- x_paused as a known reason ----------------------------------------------

    def test_x_paused_is_a_known_refusal_reason(self):
        self.assertIn("x_paused", post_queue.REASONS)
        entry = self.add(self.write_draft("draft.md"))
        for _ in range(3):
            code, data, _ = self.run_tool("refused", entry["id"],
                                          "--reason", "x_paused", "--now", T1)
            self.assertEqual(code, 0, data)
        stored = self.entries()[0]
        self.assertEqual(stored["status"], "queued")
        self.assertIsNone(stored["next_try"])
        self.assertEqual(stored["refusal_count"], 3)

    # --- pause-status --------------------------------------------------------------

    def test_pause_status_prints_the_pause_file(self):
        self.write_pause({"paused": True, "next_try": epoch(T2),
                          "seen_at": epoch(T1), "rule": "x_paused",
                          "source": "refusal"})
        code, data, err = self.run_tool("pause-status", "--now", T1)
        self.assertEqual(code, 0, err)
        self.assertEqual(data, {"next_try": epoch(T2), "paused": True,
                                "rule": "x_paused", "seen_at": epoch(T1),
                                "source": "refusal"})

    def test_pause_status_without_a_file_is_not_paused(self):
        code, data, err = self.run_tool("pause-status", "--now", T1)
        self.assertEqual(code, 0, err)
        self.assertEqual(data, {"next_try": None, "paused": False,
                                "rule": None, "seen_at": epoch(T1),
                                "source": None})

    def test_pause_status_with_a_corrupt_file_exits_2(self):
        Path(self.pause_file).write_text("[1, 2", encoding="utf-8")
        code, data, err = self.run_tool("pause-status", "--now", T1)
        self.assertEqual(code, 2)
        self.assertIsNone(data)
        self.assertTrue(Path(self.pause_file + ".bad").exists())

    # --- the cron job, the prompt and the docs --------------------------------------

    def test_cron_job_runs_the_drain_every_15_minutes(self):
        jobs = cron_policy.load(BRAIN / "cron.toml", REPO / "evals" / "cron.pinned.toml")
        job = next(j for j in jobs if j["name"] == "teeny.post-queue-drain")
        self.assertEqual(job["kind"], "shell")
        self.assertEqual(job["command"], "bin/box post-queue drain")
        self.assertEqual((job["expr"], job["tz"]), ("7-59/15 * * * *", "UTC"))
        self.assertIs(job["enabled"], True)
        self.assertEqual((job["catch_up_secs"], job["make_up_secs"]), (0, 0))
        with open(BRAIN / "cron.toml", "rb") as fh:
            doc = tomllib.load(fh)
        self.assertLessEqual(len(doc["jobs"]), cron_policy.MAX_JOBS)

    def test_the_job_never_catches_up_a_missed_slot(self):
        with open(BRAIN / "cron.toml", "rb") as fh:
            doc = tomllib.load(fh)
        job = doc["jobs"]["post-queue-drain"]
        self.assertNotIn("catch_up", job)
        self.assertNotIn("make_up_hours", job)

    def test_mind_prompt_contains_the_quoted_line_verbatim(self):
        # There is no section named `interface` in mind.md (issue #1336 says
        # the line goes in `interface`): it sits in the inbox pass, where
        # post-queue is already named, shortened at the maintainer's
        # request so the prompt stays under its 9,400-byte cap, with the
        # pause prohibition bounded by next_try.
        text = (REPO / "brain" / "agents" / "mind.md").read_text(encoding="utf-8")
        self.assertIn(MIND_LINE, text)
        self.assertLess(len(text.encode("utf-8")), 9_400)

    def test_architecture_doc_names_the_drain_job(self):
        text = (REPO / "docs" / "architecture.md").read_text(encoding="utf-8")
        self.assertIn("`post-queue-drain` (`bin/box post-queue drain`", text)

    def test_docs_say_staged_posts_wait_in_post_queue(self):
        text = (REPO / "docs" / "mind.md").read_text(encoding="utf-8")
        self.assertIn("staged X posts wait in post-queue", text)


if __name__ == "__main__":
    unittest.main()
