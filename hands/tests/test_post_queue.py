"""Tests for home/tools/post-queue/run.py (issue #839).

The tool is loaded from source, never imported as a module: its folder name
has a dash. Every test runs the real command entry point against a queue in
a temporary directory, with an explicit --now so no test depends on the
clock.
"""
from __future__ import annotations

import contextlib
import fcntl
import importlib.util
import io
import json
import os
import tempfile
import threading
import time
import tomllib
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "home" / "tools" / "post-queue" / "run.py"

_spec = importlib.util.spec_from_file_location("post_queue", TOOL)
post_queue = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(post_queue)

T0 = "2026-12-03T06:00:00Z"
T1 = "2026-12-03T07:00:00Z"
T2 = "2026-12-03T12:00:00Z"
T3 = "2026-12-04T06:00:00Z"
T4 = "2026-12-04T12:00:00Z"


class PostQueueTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.queue = str(Path(self.tmp.name) / "post-queue.jsonl")

    def tearDown(self):
        self.tmp.cleanup()

    def run_tool(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = post_queue.main(["--queue", self.queue, *argv])
        text = out.getvalue()
        return code, json.loads(text) if text.strip() else None

    def add(self, ref, priority="0", expiry=None, now=T0, kind=None, ready=None):
        argv = ["add", ref, priority]
        if expiry is not None:
            argv.append(expiry)
        if kind is not None:
            argv += ["--kind", kind]
        if ready is not None:
            argv += ["--ready", ready]
        argv += ["--now", now]
        code, data = self.run_tool(*argv)
        self.assertEqual(code, 0, data)
        return data["entry"]

    def test_add_twice_leaves_one_entry(self):
        first = self.add("notes/draft-embryo.md", "5")
        code, data = self.run_tool("add", "notes/draft-embryo.md", "5", "--now", T0)
        self.assertEqual(code, 0)
        self.assertTrue(data["already_queued"])
        self.assertEqual(data["entry"]["id"], first["id"])
        entries = post_queue.load_queue(self.queue)
        self.assertEqual(len(entries), 1)

    def test_release_is_returned_ahead_of_an_older_thought(self):
        thought = self.add("notes/old-thought.md", "99", now=T0)
        release = self.add("notes/new-release.md", "0", now=T1, kind="release")
        code, data = self.run_tool("next", "--now", T1)
        self.assertEqual(code, 0)
        self.assertEqual(data["entry"]["id"], release["id"])
        self.assertNotEqual(data["entry"]["id"], thought["id"])

    def test_expiring_entry_beats_an_older_entry_without_expiry(self):
        old = self.add("notes/old-thought.md", "99", now=T0)
        expiring = self.add("notes/stale-show.md", "0", expiry=T2, now=T1, kind="show")
        code, data = self.run_tool("next", "--now", T1)
        self.assertEqual(code, 0)
        self.assertEqual(data["entry"]["id"], expiring["id"])
        self.assertNotEqual(data["entry"]["id"], old["id"])

    def test_ready_time_defers_an_entry_and_reports_the_next_look(self):
        entry = self.add("notes/later.md", ready=T2)
        code, data = self.run_tool("next", "--now", T1)
        self.assertEqual(code, 0)
        self.assertIsNone(data["entry"])
        self.assertEqual(data["look_again_at"], T2)
        _, data = self.run_tool("next", "--now", T2)
        self.assertEqual(data["entry"]["id"], entry["id"])

    def test_cap_carries_entry_as_waiting_and_records_the_miss(self):
        entry = self.add("notes/release.md", kind="release")
        code, data = self.run_tool("refused", entry["id"], "--reason", "cap", "--now", T1)
        self.assertEqual(code, 0)
        self.assertEqual(data["entry"]["status"], "waiting")
        self.assertEqual(data["entry"]["events"][-1]["result"], "carried")
        self.assertEqual(data["entry"]["events"][-1]["reason"], "no-slot")
        _, stats = self.run_tool("stats", "--days", "7", "--now", T2)
        self.assertEqual(stats["carried"], 1)
        self.assertEqual(stats["waiting"], 1)
        self.assertEqual(stats["no_slot_refused"], 1)

    def test_no_slot_refused_counts_only_cap_refusals(self):
        carried = self.add("notes/carried-twice.md")
        self.run_tool("refused", carried["id"], "--reason", "cap", "--now", T1)
        self.run_tool("refused", carried["id"], "--reason", "cap", "--now", T2)
        other = self.add("notes/refused-other.md")
        self.run_tool("refused", other["id"], "--reason", "other", "--now", T1)
        self.run_tool("refused", other["id"], "--reason", "gap", "--now", T2)
        _, stats = self.run_tool("stats", "--days", "7", "--now", T3)
        self.assertEqual(stats["no_slot_refused"], 2)
        self.assertEqual(stats["refused"], 2)

    def test_legacy_entry_without_new_fields_still_loads_and_runs(self):
        legacy = {"id": "legacy01", "ref": "notes/legacy.md", "priority": 4,
                  "added": T0, "expires": None, "status": "queued",
                  "next_try": None, "refusals": [], "refusal_count": 0}
        Path(self.queue).write_text(json.dumps(legacy) + "\n", encoding="utf-8")
        code, data = self.run_tool("next", "--now", T1)
        self.assertEqual(code, 0)
        self.assertEqual(data["entry"]["id"], "legacy01")
        self.assertEqual(data["entry"].get("kind", "thought"), "thought")

    def test_stats_days_counts_all_result_kinds(self):
        posted = self.add("notes/posted.md")
        self.run_tool("sent", posted["id"], "--now", T1)
        carried = self.add("notes/carried.md")
        self.run_tool("refused", carried["id"], "--reason", "cap", "--now", T1)
        refused = self.add("notes/refused.md")
        self.run_tool("refused", refused["id"], "--reason", "other", "--now", T1)
        self.add("notes/expired.md", expiry=T1)
        self.run_tool("next", "--now", T1)
        code, stats = self.run_tool("stats", "--days", "7", "--now", T2)
        self.assertEqual(code, 0)
        for result in ("posted", "carried", "expired", "refused"):
            self.assertEqual(stats[result], 1, result)

    def test_no_slot_loss_and_longest_wait_are_measured(self):
        lost = self.add("notes/lost.md", expiry=T2, kind="release")
        self.run_tool("refused", lost["id"], "--reason", "cap", "--now", T1)
        self.run_tool("next", "--now", T2)
        posted = self.add("notes/posted.md", kind="release", ready=T1)
        self.run_tool("sent", posted["id"], "--now", T2)
        _, stats = self.run_tool("stats", "--days", "7", "--now", T2)
        self.assertEqual(stats["no_slot_lost"], 1)
        self.assertEqual(stats["longest_ready_to_posted_seconds"], 5 * 60 * 60)

    def test_waiting_entry_is_parked_by_three_non_cap_refusals(self):
        entry = self.add("notes/waiting-park.md")
        self.run_tool("refused", entry["id"], "--reason", "cap", "--now", T1)
        for hour in ("08", "09"):
            _, data = self.run_tool("refused", entry["id"], "--reason", "other",
                                    "--now", f"2026-12-03T{hour}:00:00Z")
            self.assertEqual(data["entry"]["status"], "waiting")
        _, data = self.run_tool("refused", entry["id"], "--reason", "other",
                                "--now", "2026-12-03T10:00:00Z")
        self.assertEqual(data["entry"]["status"], "parked")
        _, nxt = self.run_tool("next", "--now", T3)
        self.assertIsNone(nxt["entry"])

    def test_repeated_cap_carries_do_not_park_an_entry(self):
        entry = self.add("notes/carry-forever.md")
        for day in ("03", "04", "05", "06"):
            _, data = self.run_tool("refused", entry["id"], "--reason", "cap",
                                    "--now", f"2026-12-{day}T06:00:00Z")
        self.assertEqual(data["entry"]["status"], "waiting")

    def test_retryable_refusals_that_later_post_are_not_lost_posts(self):
        entry = self.add("notes/recovers.md")
        self.run_tool("refused", entry["id"], "--reason", "gap", "--now", T1)
        self.run_tool("refused", entry["id"], "--reason", "cap", "--now", T2)
        self.run_tool("refused", entry["id"], "--reason", "other", "--now", T3)
        self.run_tool("sent", entry["id"], "--now", T4)
        _, stats = self.run_tool("stats", "--days", "7", "--now", T4)
        self.assertEqual(stats["no_slot_lost"], 0)
        self.assertEqual(stats["refused"], 2)

    def test_refusal_before_the_carry_is_not_a_no_slot_loss(self):
        entry = self.add("notes/early-refusal.md", expiry="2026-12-05T12:00:00Z")
        self.run_tool("refused", entry["id"], "--reason", "gap", "--now", T1)
        self.run_tool("refused", entry["id"], "--reason", "cap", "--now", T2)
        self.run_tool("next", "--now", "2026-12-06T00:00:00Z")
        _, stats = self.run_tool("stats", "--days", "7", "--now", "2026-12-06T00:00:00Z")
        self.assertEqual(stats["no_slot_lost"], 1)
        other = self.add("notes/early-only.md", now=T3)
        self.run_tool("refused", other["id"], "--reason", "voice", "--now", T3)
        _, stats = self.run_tool("stats", "--days", "7", "--now", "2026-12-06T00:00:00Z")
        self.assertEqual(stats["no_slot_lost"], 1)

    def test_a_refusal_that_parks_after_a_carry_is_a_no_slot_loss(self):
        entry = self.add("notes/parks.md")
        self.run_tool("refused", entry["id"], "--reason", "cap", "--now", T1)
        for hour in ("08", "09", "10"):
            self.run_tool("refused", entry["id"], "--reason", "other",
                          "--now", f"2026-12-03T{hour}:00:00Z")
        _, stats = self.run_tool("stats", "--days", "7", "--now", T3)
        self.assertEqual(stats["no_slot_lost"], 1)

    def test_stats_rejects_a_huge_days_value_cleanly(self):
        code, _ = self.run_tool("stats", "--days", "99999999999")
        self.assertEqual(code, 1)

    def test_stats_rejects_a_bad_since_flag_cleanly(self):
        # A bad positional time already failed; a bad --since used to parse
        # to None and silently count the whole queue unfiltered.
        self.add("notes/stats.md")
        code, data = self.run_tool("stats", "--since", "garbage")
        self.assertEqual(code, 1)
        self.assertIsNone(data)
        code, data = self.run_tool("stats", "--since", T0)
        self.assertEqual(code, 0)
        self.assertEqual(data["total"], 1)

    def test_stats_rejects_since_and_days_together_cleanly(self):
        # --since and --days are alternatives (usage: [--since <time> |
        # --days N]); giving both used to silently drop --since and count
        # the --days window instead.
        self.add("notes/stats.md", now="2026-11-30T00:00:00Z")
        code, data = self.run_tool("stats", "--since", T0, "--days", "7",
                                   "--now", T4)
        self.assertEqual(code, 1)
        self.assertIsNone(data)
        code, data = self.run_tool("stats", T0, "--days", "7", "--now", T4)
        self.assertEqual(code, 1)
        self.assertIsNone(data)

    def test_sent_after_expiry_still_records_the_post(self):
        entry = self.add("notes/late-ack.md", expiry=T1, kind="release")
        self.run_tool("refused", entry["id"], "--reason", "cap", "--now", T0)
        self.run_tool("next", "--now", T2)  # another command expires it first
        code, data = self.run_tool("sent", entry["id"], "--now", T2)
        self.assertEqual(code, 0)
        self.assertEqual(data["entry"]["status"], "sent")
        self.assertEqual(data["entry"]["events"][-1]["result"], "posted")
        _, stats = self.run_tool("stats", "--days", "7", "--now", T2)
        self.assertEqual(stats["posted"], 1)
        self.assertEqual(stats["no_slot_lost"], 0)

    def test_stats_days_groups_counts_by_utc_day(self):
        a = self.add("notes/day-a.md")
        self.run_tool("refused", a["id"], "--reason", "cap", "--now", T1)
        self.run_tool("sent", a["id"], "--now", T3)
        b = self.add("notes/day-b.md")
        self.run_tool("refused", b["id"], "--reason", "other", "--now", T3)
        _, stats = self.run_tool("stats", "--days", "7", "--now", T4)
        self.assertEqual(stats["by_day"], {
            "2026-12-03": {"posted": 0, "carried": 1, "expired": 0, "refused": 0},
            "2026-12-04": {"posted": 1, "carried": 0, "expired": 0, "refused": 1},
        })

    def test_stats_days_ignores_events_after_the_window_end(self):
        entry = self.add("notes/future.md")
        self.run_tool("sent", entry["id"], "--now", "2026-12-05T00:00:00Z")
        old = self.add("notes/old.md", now="2026-11-01T00:00:00Z")
        self.run_tool("sent", old["id"], "--now", "2026-11-01T01:00:00Z")
        _, stats = self.run_tool("stats", "--days", "7", "--now", T1)
        self.assertEqual(stats["posted"], 0)
        self.assertEqual(stats["by_day"], {})
        self.assertEqual(stats["longest_ready_to_posted_seconds"], 0)

    def test_loss_at_cutoff_is_stable_until_the_late_acknowledgement(self):
        entry = self.add("notes/late.md", expiry=T3)
        self.run_tool("refused", entry["id"], "cap", "--now", T0)
        self.run_tool("next", "--now", T3)
        self.run_tool("sent", entry["id"], "--now", T4)
        # The carry predates the window but still explains the loss.
        _, past = self.run_tool("stats", "--days", "1", "--now", "2026-12-04T07:00:00Z")
        self.assertEqual((past["carried"], past["expired"], past["posted"]), (0, 1, 0))
        self.assertEqual(past["no_slot_lost"], 1)
        _, now = self.run_tool("stats", "--days", "1", "--now", T4)
        self.assertEqual((now["posted"], now["no_slot_lost"]), (1, 0))

    def test_a_future_carry_cannot_explain_an_earlier_loss(self):
        entry = self.add("notes/clock.md")
        self.run_tool("refused", entry["id"], "cap", "--now", T3)
        self.run_tool("refused", entry["id"], "voice", "--now", T1)
        _, stats = self.run_tool("stats", "--days", "7", "--now", T2)
        self.assertEqual((stats["carried"], stats["refused"], stats["no_slot_lost"]), (0, 1, 0))
        _, both_in_window = self.run_tool("stats", "--days", "7", "--now", T4)
        self.assertEqual(
            (both_in_window["carried"], both_in_window["refused"], both_in_window["no_slot_lost"]),
            (1, 1, 0),
        )

    def test_later_parking_does_not_make_a_retryable_refusal_final(self):
        entry = self.add("notes/retry.md")
        self.run_tool("refused", entry["id"], "cap", "--now", T0)
        for when in (T1, T2, T3):
            self.run_tool("refused", entry["id"], "other", "--now", when)
        _, past = self.run_tool("stats", "--days", "7", "--now", T2)
        self.assertEqual((past["refused"], past["no_slot_lost"]), (2, 0))
        _, now = self.run_tool("stats", "--days", "7", "--now", T3)
        self.assertEqual((now["refused"], now["no_slot_lost"]), (3, 1))

    def test_next_returns_at_most_one_due_entry(self):
        low = self.add("notes/draft-low.md", "1")
        high = self.add("notes/draft-high.md", "9")
        parked = self.add("notes/draft-parked.md", "10")
        for _ in range(3):
            self.run_tool("refused", parked["id"], "--reason", "other", "--now", T0)
        expired = self.add("notes/draft-old.md", "8", "2026-12-03T05:00:00Z")
        self.assertEqual(expired["expires"], "2026-12-03T05:00:00Z")
        code, data = self.run_tool("next", "--now", T1)
        self.assertEqual(code, 0)
        self.assertIsNotNone(data["entry"])
        self.assertEqual(data["entry"]["id"], high["id"])
        self.assertNotEqual(data["entry"]["id"], low["id"])
        self.assertNotEqual(data["entry"]["id"], parked["id"])

    def test_next_never_returns_expired_parked_or_needs_rewrite(self):
        expired = self.add("notes/draft-old.md", "9", "2026-12-03T05:00:00Z")
        rewrite = self.add("notes/draft-voice.md", "9")
        self.run_tool("refused", rewrite["id"], "--reason", "voice", "--now", T0)
        code, data = self.run_tool("next", "--now", T1)
        self.assertEqual(code, 0)
        self.assertIsNone(data["entry"])
        self.assertIsNone(data["look_again_at"])

    def test_gap_refusal_sets_one_later_retry_time(self):
        entry = self.add("notes/draft-gap.md", "5")
        code, data = self.run_tool("refused", entry["id"], "--reason", "gap", "--now", T1)
        self.assertEqual(code, 0)
        self.assertEqual(data["entry"]["next_try"], "2026-12-03T13:00:00Z")
        _, before = self.run_tool("next", "--now", T2)
        self.assertIsNone(before["entry"])
        self.assertEqual(before["look_again_at"], "2026-12-03T13:00:00Z")
        _, after = self.run_tool("next", "--now", "2026-12-03T13:00:00Z")
        self.assertEqual(after["entry"]["id"], entry["id"])

    def test_cap_refusal_sets_one_later_retry_time(self):
        entry = self.add("notes/draft-cap.md", "5")
        code, data = self.run_tool("refused", entry["id"], "--reason", "cap", "--now", T1)
        self.assertEqual(code, 0)
        self.assertEqual(data["entry"]["next_try"], "2026-12-04T00:00:00Z")
        _, before = self.run_tool("next", "--now", T2)
        self.assertIsNone(before["entry"])
        _, after = self.run_tool("next", "--now", "2026-12-04T00:00:00Z")
        self.assertEqual(after["entry"]["id"], entry["id"])

    def test_voice_refusal_is_never_retried_unchanged(self):
        entry = self.add("notes/draft-voice.md", "5")
        code, data = self.run_tool("refused", entry["id"], "--reason", "voice", "--now", T0)
        self.assertEqual(code, 0)
        self.assertEqual(data["entry"]["status"], "needs-rewrite")
        self.assertIsNone(data["entry"]["next_try"])
        _, later = self.run_tool("next", "--now", T4)
        self.assertIsNone(later["entry"])

    def test_three_refusals_park_an_entry(self):
        entry = self.add("notes/draft-park.md", "5")
        for i, when in enumerate((T0, T1, T2)):
            code, data = self.run_tool("refused", entry["id"], "--reason", "other", "--now", when)
            self.assertEqual(code, 0)
            if i < 2:
                self.assertEqual(data["entry"]["status"], "queued")
        self.assertEqual(data["entry"]["status"], "parked")
        self.assertEqual(data["entry"]["refusal_count"], 3)
        _, later = self.run_tool("next", "--now", T4)
        self.assertIsNone(later["entry"])

    def test_sent_closes_an_entry(self):
        entry = self.add("notes/draft-sent.md", "5")
        code, data = self.run_tool("sent", entry["id"], "--now", T1)
        self.assertEqual(code, 0)
        self.assertEqual(data["entry"]["status"], "sent")
        _, data = self.run_tool("next", "--now", T1)
        self.assertIsNone(data["entry"])

    def test_stats_counts_more_than_two_refusals(self):
        parked = self.add("notes/draft-park.md", "5")
        for when in (T0, T1, T2):
            self.run_tool("refused", parked["id"], "--reason", "other", "--now", when)
        self.add("notes/draft-fresh.md", "1")
        code, data = self.run_tool("stats", "--since", T0)
        self.assertEqual(code, 0)
        self.assertEqual(data["total"], 2)
        self.assertEqual(data["parked"], 1)
        self.assertEqual(data["queued"], 1)
        self.assertEqual(data["more_than_two_refusals"], 1)

    def test_refused_unknown_id_fails(self):
        code, _ = self.run_tool("refused", "deadbeef", "--reason", "gap", "--now", T0)
        self.assertEqual(code, 1)

    def test_voice_refusal_stays_needs_rewrite_at_three_refusals(self):
        entry = self.add("notes/draft-v3.md", "5")
        self.run_tool("refused", entry["id"], "--reason", "gap", "--now", T0)
        self.run_tool("refused", entry["id"], "--reason", "gap", "--now", T1)
        _, data = self.run_tool("refused", entry["id"], "--reason", "voice", "--now", T2)
        self.assertEqual(data["entry"]["status"], "needs-rewrite")
        _, stats = self.run_tool("stats")
        self.assertEqual(stats["needs_rewrite"], 1)

    def test_refused_only_works_on_a_queued_entry(self):
        entry = self.add("notes/draft-nq.md", "5")
        self.run_tool("refused", entry["id"], "--reason", "voice", "--now", T0)
        code, _ = self.run_tool("refused", entry["id"], "--reason", "gap", "--now", T1)
        self.assertEqual(code, 1)

    def test_expired_entries_are_closed_and_their_ref_can_be_queued_again(self):
        entry = self.add("notes/draft-exp.md", "5", expiry=T1)
        _, data = self.run_tool("next", "--now", T2)
        self.assertIsNone(data["entry"])
        _, stats = self.run_tool("stats")
        self.assertEqual(stats["expired"], 1)
        code, again = self.run_tool("add", "notes/draft-exp.md", "5", "--now", T2)
        self.assertEqual(code, 0)
        self.assertFalse(again["already_queued"])
        self.assertNotEqual(again["entry"]["id"], entry["id"])

    def test_add_closes_an_expired_duplicate_without_a_next(self):
        self.add("notes/draft-exp2.md", "5", expiry=T1)
        _, again = self.run_tool("add", "notes/draft-exp2.md", "5", "--now", T2)
        self.assertFalse(again["already_queued"])

    def test_two_runs_at_once_keep_every_entry(self):
        import subprocess, sys
        procs = [subprocess.Popen([sys.executable, str(TOOL), "--queue", self.queue,
                                   "add", f"notes/d{i}.md"], stdout=subprocess.DEVNULL)
                 for i in range(12)]
        for p in procs:
            self.assertEqual(p.wait(), 0)
        _, stats = self.run_tool("stats")
        self.assertEqual(stats["total"], 12)
        self.assertEqual([f for f in Path(self.queue).parent.iterdir()
                          if f.name.endswith(".tmp")], [])

    def test_default_queue_path_is_the_homes_work_folder_with_the_box(self):
        import os
        old = os.environ.get("TEENY_CLI")
        os.environ["TEENY_CLI"] = "/h/bin/teeny"
        try:
            self.assertEqual(post_queue.default_queue_path(), "/h/work/post-queue.jsonl")
        finally:
            if old is None:
                del os.environ["TEENY_CLI"]
            else:
                os.environ["TEENY_CLI"] = old

    def test_out_of_range_offset_time_is_unusable_not_a_crash(self):
        # The same OverflowError #954 fixed in changed-since: fromisoformat
        # parses these, but astimezone(utc) overflows the datetime range.
        for bad in ("9999-12-31T23:59:59-14:00", "0001-01-01T00:00:00+14:00"):
            self.assertIsNone(post_queue.parse_time(bad))
        # A bad --now is a clean usage failure, not a traceback.
        code, _ = self.run_tool("next", "--now", "9999-12-31T23:59:59-14:00")
        self.assertEqual(code, 1)
        # A stored entry whose expiry overflows is treated as never
        # expiring, so the queue still answers instead of crashing.
        entry = self.add("notes/old-thought.md", "0", now=T0)
        entries = post_queue.load_queue(self.queue)
        entries[0]["expires"] = "9999-12-31T23:59:59-14:00"
        post_queue.save_queue(self.queue, entries)
        code, data = self.run_tool("next", "--now", T1)
        self.assertEqual(code, 0)
        self.assertEqual(data["entry"]["id"], entry["id"])

    def test_a_malformed_queue_row_is_a_clean_error_not_a_traceback(self):
        # A queue row of the wrong shape (a hand edit, a corrupt write, an
        # old row with a mistyped field) must read like an unreadable line
        # — exit 2 — instead of crashing the command with a traceback.
        bad_rows = [
            ("123", ["next", "--now", T1]),
            (json.dumps({"id": "a1", "ref": "r", "status": "queued",
                         "expires": 123}), ["next", "--now", T1]),
            (json.dumps({"id": "a1", "ref": "r", "status": "queued",
                         "priority": "high"}), ["next", "--now", T1]),
            (json.dumps({"id": "a1", "ref": "r", "status": "queued",
                         "refusal_count": "abc"}), ["stats", "--now", T1]),
            (json.dumps({"id": "a1", "ref": "r", "status": "queued",
                         "events": "oops"}), ["stats", "--now", T1]),
            (json.dumps({"id": "a1", "ref": "r", "status": "queued",
                         "refusals": ["gap"]}),
             ["refused", "a1", "--reason", "gap", "--now", T1]),
        ]
        for bad, argv in bad_rows:
            with self.subTest(row=bad):
                Path(self.queue).write_text(bad + "\n", encoding="utf-8")
                err = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()), \
                        contextlib.redirect_stderr(err):
                    with self.assertRaises(SystemExit) as caught:
                        post_queue.main(["--queue", self.queue, *argv])
                self.assertEqual(caught.exception.code, 2)
                self.assertIn("unreadable line", err.getvalue())
                self.assertNotIn("Traceback", err.getvalue())
        # parse_time itself never crashes on a non-string time either.
        for bad in (123, True, 1.5, ["2026-01-01"]):
            self.assertIsNone(post_queue.parse_time(bad))

    def test_a_queue_line_nested_too_deeply_is_an_unreadable_line_not_a_traceback(self):
        # A queue line nested deeper than this interpreter can parse (json
        # recurses per level) must read like an unreadable line — exit 2 —
        # instead of crashing the command with a RecursionError traceback.
        # The line is built as text: json.dumps itself recurses and would
        # fail before the tool ever saw the line.
        deep = "[" * 20000 + "]" * 20000
        Path(self.queue).write_text(deep + "\n", encoding="utf-8")
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as caught:
                post_queue.main(["--queue", self.queue, "next", "--now", T1])
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("unreadable line", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())

    def test_a_queue_file_with_invalid_utf8_exits_2_instead_of_crashing(self):
        # A corrupt queue file with invalid UTF-8 bytes must exit 2 with a
        # clean error message instead of crashing with UnicodeDecodeError.
        Path(self.queue).write_bytes(b"\xff\xfe\n")
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as caught:
                post_queue.main(["--queue", self.queue, "next", "--now", T1])
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("cannot read", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())

    def test_calendar_edge_now_does_not_crash_next_or_refused(self):
        # At the top of Python's calendar (9999-12-31), adding 24h in
        # next_score or 6h / 1d for gap/cap retries used to raise an
        # unhandled OverflowError instead of scoring cleanly or refusing.
        edge = "9999-12-31T20:00:00Z"
        expiring = self.add("notes/edge-expiring.md", expiry="9999-12-31T23:00:00Z", now="9999-12-31T10:00:00Z")
        later = self.add("notes/edge-no-expiry.md", now="9999-12-31T09:00:00Z")
        code, data = self.run_tool("next", "--now", edge)
        self.assertEqual(code, 0)
        self.assertEqual(data["entry"]["id"], expiring["id"])
        before = Path(self.queue).read_text(encoding="utf-8")
        for reason in ("cap", "gap"):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code, data = self.run_tool("refused", later["id"], "--reason", reason, "--now", edge)
            self.assertEqual(code, 1, reason)
            self.assertIsNone(data)
            self.assertNotIn("Traceback", err.getvalue())
            self.assertEqual(Path(self.queue).read_text(encoding="utf-8"), before)

    def test_the_mind_prompt_names_a_command_its_shell_can_run(self):
        # The mind's home has bin/teeny only, not bin/box: it runs a tool from
        # its copy of the repo, as the voice-data-gate skill does.
        text = (REPO / "brain" / "agents" / "mind.md").read_text(encoding="utf-8")
        self.assertIn("python3 -I repo/home/tools/post-queue/run.py next", text)
        self.assertNotIn("bin/box post-queue", text)
        self.assertIn("voice-data-gate", text)


class PostQueueStatusTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        (self.home / "bin").mkdir(parents=True)
        (self.home / "work").mkdir(parents=True)
        (self.home / "notes").mkdir(parents=True)
        self.queue = self.home / "work" / "post-queue.jsonl"
        self.work_status = self.home / "work" / "post-queue-status.json"
        self._env = mock.patch.dict(
            os.environ,
            {"TEENY_CLI": str(self.home / "bin" / "teeny")},
            clear=False,
        )
        self._env.start()
        self.addCleanup(self._env.stop)

    def run_tool(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = post_queue.main(["--queue", str(self.queue), *argv])
        text = out.getvalue()
        return code, (json.loads(text) if text.strip() else None), err.getvalue()

    def write_rows(self, rows):
        with self.queue.open("w", encoding="utf-8") as fh:
            for row in rows:
                fh.write((row if isinstance(row, str) else json.dumps(row, sort_keys=True)) + "\n")

    def test_due_parked_and_sent_counts_depth_and_work_file(self):
        (self.home / "notes" / "due.md").write_text("draft due\n", encoding="utf-8")
        (self.home / "notes" / "parked.md").write_text("draft parked\n", encoding="utf-8")
        (self.home / "notes" / "sent.md").write_text("draft sent\n", encoding="utf-8")
        due_row = post_queue.new_entry("notes/due.md", 0, None, post_queue.parse_time(T0))
        parked_row = post_queue.new_entry("notes/parked.md", 0, None, post_queue.parse_time(T0))
        parked_row["status"] = "parked"
        sent_row = post_queue.new_entry("notes/sent.md", 0, None, post_queue.parse_time(T0))
        sent_row["status"] = "sent"
        self.write_rows([due_row, parked_row, sent_row])

        now = "2026-12-04T23:30:00Z"  # 41.5 hours after T0 (2026-12-03T06:00:00Z)
        code, data, err = self.run_tool("status", "--now", now)
        self.assertEqual(code, 0, err)
        self.assertEqual(data["depth"], 1)
        self.assertEqual(data["by_state"]["due"], 1)
        self.assertEqual(data["by_state"]["parked"], 1)
        self.assertEqual(data["by_state"]["sent"], 1)
        self.assertEqual(data["by_state"]["expired"], 0)
        self.assertEqual(data["oldest_due_age_h"], 41.5)
        self.assertEqual(data["next"], "notes/due.md")
        self.assertEqual(data["unresolved"], 0)
        self.assertEqual(data["generated"], now)
        self.assertNotIn("queue_file", data)
        written = json.loads(self.work_status.read_text(encoding="utf-8"))
        self.assertEqual(written, data)

    def test_status_leaves_queue_byte_for_byte_unchanged_and_closes_expired(self):
        (self.home / "notes" / "live.md").write_text("ok\n", encoding="utf-8")
        live = post_queue.new_entry("notes/live.md", 0, post_queue.parse_time(T4), post_queue.parse_time(T0))
        self.write_rows([live])
        before_bytes = self.queue.read_bytes()

        code, data, err = self.run_tool("status", "--now", T1)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.queue.read_bytes(), before_bytes)
        self.assertEqual(data["depth"], 1)

        # Once expiry passes, close_expired marks the entry expired before counting.
        code2, data2, err2 = self.run_tool("status", "--now", T4)
        self.assertEqual(code2, 0, err2)
        self.assertEqual(data2["depth"], 0)
        self.assertEqual(data2["by_state"]["due"], 0)
        self.assertEqual(data2["by_state"]["expired"], 1)
        self.assertIsNone(data2["next"])
        self.assertIsNone(data2["oldest_due_age_h"])
        reloaded = post_queue.load_queue(str(self.queue))
        self.assertEqual(reloaded[0]["status"], "expired")

    def test_missing_reference_under_home_is_counted_unresolved(self):
        (self.home / "notes" / "present.md").write_text("ok\n", encoding="utf-8")
        e1 = post_queue.new_entry("notes/present.md", 0, None, post_queue.parse_time(T0))
        e2 = post_queue.new_entry("notes/missing.md", 0, None, post_queue.parse_time(T1))
        e3 = post_queue.new_entry("notes", 0, None, post_queue.parse_time(T1))  # directory, not a file
        self.write_rows([e1, e2, e3])

        code, data, err = self.run_tool("status", "--now", T2)
        self.assertEqual(code, 0, err)
        self.assertEqual(data["unresolved"], 2)
        by_ref = {row["ref"]: row for row in data["entries"]}
        self.assertIs(by_ref["notes/present.md"]["resolves"], True)
        self.assertIs(by_ref["notes/missing.md"]["resolves"], False)
        self.assertIs(by_ref["notes"]["resolves"], False)

    def test_reference_outside_home_reports_unresolved_without_reading_outside(self):
        outside = Path(self.tmp.name) / "secret.txt"
        outside.write_text("do not read\n", encoding="utf-8")
        refs = [
            "../secret.txt",
            str(outside),
            "/etc/passwd",
            "notes/../../secret.txt",
        ]
        entries = [post_queue.new_entry(ref, 0, None, post_queue.parse_time(T0)) for ref in refs]
        self.write_rows(entries)

        code, data, err = self.run_tool("status", "--now", T1)
        self.assertEqual(code, 0, err)
        self.assertEqual(data["unresolved"], len(refs))
        self.assertTrue(all(row["resolves"] is False for row in data["entries"]))

        # Verify ref_resolves rejects outside references before making any
        # filesystem syscalls (lstat, open, readlink, stat).
        bomb = AssertionError("must not touch filesystem for outside reference")
        with mock.patch.object(post_queue.os, "lstat", side_effect=bomb), \
                mock.patch.object(post_queue.os, "open", side_effect=bomb), \
                mock.patch.object(post_queue.os, "readlink", side_effect=bomb), \
                mock.patch.object(post_queue.os, "stat", side_effect=bomb):
            for ref in ("../secret.txt", "/etc/passwd", "notes/../../secret.txt"):
                self.assertIs(post_queue.ref_resolves(ref, str(self.home)), False)

        # Escaping symlink and outside-detour symlink chains must resolve False,
        # while a contained symlink inside state/home/ resolves True.
        (self.home / "notes" / "real.md").write_text("ok\n", encoding="utf-8")
        escape_link = self.home / "notes" / "escape.md"
        outside_dir = Path(self.tmp.name) / "outside_detour"
        outside_dir.mkdir(exist_ok=True)
        back_link = outside_dir / "back"
        detour_link = self.home / "notes" / "detour"
        inside_link = self.home / "notes" / "alias.md"
        try:
            escape_link.symlink_to(outside)
            back_link.symlink_to(self.home / "notes", target_is_directory=True)
            detour_link.symlink_to(back_link, target_is_directory=True)
            inside_link.symlink_to("real.md")
        except OSError:
            pass
        else:
            self.assertIs(post_queue.ref_resolves("notes/escape.md", str(self.home)), False)
            self.assertIs(post_queue.ref_resolves("notes/detour/real.md", str(self.home)), False)
            self.assertIs(post_queue.ref_resolves("notes/alias.md", str(self.home)), True)

        # On POSIX (where os.altsep is None), backslashes are literal filename
        # characters and must not be converted into path separators.
        with mock.patch.object(post_queue.os, "altsep", None), \
                mock.patch.object(post_queue.os, "sep", "/"), \
                mock.patch.object(post_queue.os, "name", "posix"):
            self.assertEqual(
                post_queue._split_symlink_target(r"sub\draft.md", "/tmp/home"),
                ("rel", [r"sub\draft.md"], False),
            )
            self.assertEqual(
                post_queue._split_symlink_target("draft.md/", "/tmp/home"),
                ("rel", ["draft.md"], True),
            )
            self.assertEqual(
                post_queue._split_symlink_target("draft.md/.", "/tmp/home"),
                ("rel", ["draft.md"], True),
            )
        if os.altsep is None:
            sub_dir = self.home / "notes" / "sub"
            sub_dir.mkdir(exist_ok=True)
            (sub_dir / "draft.md").write_text("nested\n", encoding="utf-8")
            bslash_link = self.home / "notes" / "bslash.md"
            bslash_link.symlink_to(r"sub\draft.md")
            self.assertIs(post_queue.ref_resolves("notes/bslash.md", str(self.home)), False)
            (self.home / "notes" / r"sub\draft.md").write_text("literal\n", encoding="utf-8")
            self.assertIs(post_queue.ref_resolves("notes/bslash.md", str(self.home)), True)

        # Terminal directory semantics: a ref or final symlink ending in '/' or
        # '/.' denotes a directory, never a regular file, while an intermediate
        # directory symlink with a trailing slash still resolves files under it.
        (self.home / "notes" / "draft.md").write_text("ok\n", encoding="utf-8")
        self.assertIs(post_queue.ref_resolves("notes/draft.md", str(self.home)), True)
        self.assertIs(post_queue.ref_resolves("notes/./draft.md", str(self.home)), True)
        self.assertIs(post_queue.ref_resolves("notes/draft.md/", str(self.home)), False)
        self.assertIs(post_queue.ref_resolves("notes/draft.md/.", str(self.home)), False)
        dir_sub = self.home / "notes" / "nested_sub"
        dir_sub.mkdir(exist_ok=True)
        (dir_sub / "ok.md").write_text("ok\n", encoding="utf-8")
        slash_link = self.home / "notes" / "file_trailing_slash.md"
        dot_link = self.home / "notes" / "file_trailing_dot.md"
        dir_slash_link = self.home / "notes" / "dir_trailing_slash"
        try:
            slash_link.symlink_to("draft.md/")
            dot_link.symlink_to("draft.md/.")
            dir_slash_link.symlink_to("nested_sub/", target_is_directory=True)
        except OSError:
            pass
        else:
            self.assertIs(post_queue.ref_resolves("notes/file_trailing_slash.md", str(self.home)), False)
            self.assertIs(post_queue.ref_resolves("notes/file_trailing_dot.md", str(self.home)), False)
            self.assertIs(post_queue.ref_resolves("notes/dir_trailing_slash/ok.md", str(self.home)), True)

        # Also exercise _split_symlink_target directly so detour detection and
        # home-root absolute symlinks are tested without symlink privileges.
        home_real = os.path.realpath(str(self.home))
        self.assertIsNone(post_queue._split_symlink_target(str(outside_dir / "back"), home_real))
        self.assertEqual(post_queue._split_symlink_target("../../outside/back", home_real), ("rel", ["..", "..", "outside", "back"], False))
        self.assertEqual(post_queue._split_symlink_target(home_real, home_real), ("abs", [], True))

        # Absolute symlink equal to home_real: alias/x.md resolves True while bare alias is False.
        (self.home / "x.md").write_text("root draft\n", encoding="utf-8")
        home_alias = self.home / "home_alias"
        try:
            home_alias.symlink_to(home_real, target_is_directory=True)
        except OSError:
            pass
        else:
            self.assertIs(post_queue.ref_resolves("home_alias/x.md", str(self.home)), True)
            self.assertIs(post_queue.ref_resolves("home_alias", str(self.home)), False)

    def test_ref_resolves_descriptor_branch_handles_in_home_and_rejects_outside_swap(self):
        # Exercise the dir_fd + O_PATH + O_NOFOLLOW + os.stat(follow_symlinks=False)
        # branch explicitly on every platform, verifying O_NOFOLLOW enforcement,
        # search-only (0111) directories, pinned dir_fds, and zero FD leaks.
        import stat as _stat

        O_DIRECTORY = 0x10000
        O_NOFOLLOW = 0x20000
        O_PATH = 0x200000

        home_real = "/fake/home"
        next_fd = 100
        open_fds: dict[int, str] = {}
        open_flags_seen: list[tuple[str, int]] = []
        stat_calls: list[tuple[str, int | None, bool]] = []

        # Virtual tree:
        #   /fake/home/notes/draft.md          -> regular file
        #   /fake/home/notes/deep/ok.md        -> regular file (deep dir stays in-home)
        #   /fake/home/notes/bad_deep          -> symlink to "/outside/dir"
        #   /fake/home/search_only/draft.md    -> regular file under 0111 search-only dir
        #   /fake/home/x.md                    -> regular file
        #   /fake/home/alias                   -> symlink to "/fake/home"
        #   /fake/home/swapped                 -> symlink to "/outside/dir"
        #   /outside/dir/secret.md             -> outside regular file (reachable if O_NOFOLLOW dropped!)
        dirs = {
            "/fake/home",
            "/fake/home/notes",
            "/fake/home/notes/deep",
            "/fake/home/search_only",
            "/outside/dir",
        }
        search_only_dirs = {"/fake/home/search_only"}
        files = {
            "/fake/home/notes/draft.md",
            "/fake/home/notes/deep/ok.md",
            "/fake/home/search_only/draft.md",
            "/fake/home/x.md",
            "/outside/dir/secret.md",
        }
        links = {
            "/fake/home/alias": "/fake/home",
            "/fake/home/swapped": "/outside/dir",
            "/fake/home/notes/bad_deep": "/outside/dir",
        }
        swap_notes_on_open = False

        def resolve_name(part, dir_fd):
            if dir_fd is None:
                return part
            return open_fds[dir_fd].rstrip("/") + "/" + part

        def fake_open(path, flags, mode=0o777, *, dir_fd=None):
            nonlocal next_fd
            full = resolve_name(path, dir_fd)
            open_flags_seen.append((full, flags))
            if full in links:
                if flags & O_NOFOLLOW:
                    raise OSError("ELOOP")
                # Without O_NOFOLLOW, opening follows the symlink so dropping
                # O_NOFOLLOW makes swapped/secret.md resolve True and fails the test.
                full = links[full]
            if full in search_only_dirs and not (flags & O_PATH):
                raise PermissionError("EACCES: search-only directory requires O_PATH")
            if full not in dirs:
                raise OSError("ENOTDIR or ENOENT")
            fd = next_fd
            next_fd += 1
            open_fds[fd] = full
            if swap_notes_on_open and full == "/fake/home/notes":
                # Simulate replacing /fake/home/notes with an outside symlink AFTER
                # the descriptor is opened: the held dir_fd stays pinned to the real dir.
                links["/fake/home/notes"] = "/outside/dir"
            return fd

        def fake_close(fd):
            open_fds.pop(fd)

        def fake_stat(path, *, dir_fd=None, follow_symlinks=True):
            stat_calls.append((path, dir_fd, follow_symlinks))
            full = resolve_name(path, dir_fd)
            if full in links and not follow_symlinks:
                return mock.Mock(st_mode=_stat.S_IFLNK | 0o777)
            if full in files:
                return mock.Mock(st_mode=_stat.S_IFREG | 0o644)
            if full in dirs:
                return mock.Mock(st_mode=_stat.S_IFDIR | 0o755)
            raise FileNotFoundError(full)

        def fake_readlink(path, *, dir_fd=None):
            full = resolve_name(path, dir_fd)
            if full not in links:
                raise OSError("EINVAL")
            return links[full]

        with mock.patch.object(post_queue.os, "altsep", None), \
                mock.patch.object(post_queue.os, "sep", "/"), \
                mock.patch.object(post_queue.os, "name", "posix"), \
                mock.patch.object(post_queue.os.path, "realpath", return_value=home_real), \
                mock.patch.object(post_queue.os, "O_PATH", O_PATH, create=True), \
                mock.patch.object(post_queue.os, "O_NOFOLLOW", O_NOFOLLOW, create=True), \
                mock.patch.object(post_queue.os, "O_DIRECTORY", O_DIRECTORY, create=True), \
                mock.patch.object(post_queue.os, "open", fake_open), \
                mock.patch.object(post_queue.os, "close", fake_close), \
                mock.patch.object(post_queue.os, "stat", fake_stat), \
                mock.patch.object(post_queue.os, "readlink", fake_readlink), \
                mock.patch.object(post_queue.os, "supports_dir_fd", {fake_open, fake_stat, fake_readlink}), \
                mock.patch.object(post_queue.os, "supports_follow_symlinks", {fake_stat}):
            self.assertIs(post_queue.ref_resolves("notes/draft.md", home_real), True)
            self.assertIs(post_queue.ref_resolves("search_only/draft.md", home_real), True)
            self.assertIs(post_queue.ref_resolves("alias/x.md", home_real), True)
            self.assertIs(post_queue.ref_resolves("alias", home_real), False)
            self.assertIs(post_queue.ref_resolves("swapped/secret.md", home_real), False)
            # Mid-traversal swap of notes pathname after opening its dir_fd:
            swap_notes_on_open = True
            self.assertIs(post_queue.ref_resolves("notes/deep/ok.md", home_real), True)
            links.pop("/fake/home/notes", None)
            self.assertIs(post_queue.ref_resolves("notes/bad_deep/secret.md", home_real), False)
        self.assertEqual(open_fds, {})
        self.assertTrue(all(flags & O_PATH for _, flags in open_flags_seen))
        self.assertTrue(all(follow is False and dfd is not None for _, dfd, follow in stat_calls))
        self.assertGreaterEqual(len(stat_calls), 5)

        # Real POSIX search-only (0111) directory test when running on POSIX.
        if os.name == "posix":
            so_dir = self.home / "notes" / "exec_only"
            so_dir.mkdir(exist_ok=True)
            so_file = so_dir / "draft.md"
            so_file.write_text("ok\n", encoding="utf-8")
            so_dir.chmod(0o111)
            try:
                self.assertIs(post_queue.ref_resolves("notes/exec_only/draft.md", str(self.home)), True)
            finally:
                so_dir.chmod(0o755)

    def test_ref_resolves_fallback_rejects_swapped_accepted_directory(self):
        # On platforms without dir_fd/O_NOFOLLOW, swapping an already-accepted
        # directory with an outside-pointing symlink before examining its child
        # must fail closed before lstat touches the child path.
        import stat as _stat

        home_real = os.path.realpath(str(self.home))
        notes_path = os.path.join(home_real, "notes")
        child_path = os.path.join(notes_path, "secret.md")
        swapped = False
        child_lstat_seen = False

        def fake_lstat(path):
            nonlocal swapped, child_lstat_seen
            norm = os.path.normcase(path)
            if norm == os.path.normcase(home_real):
                return mock.Mock(st_mode=_stat.S_IFDIR | 0o755, st_dev=1, st_ino=10)
            if norm == os.path.normcase(notes_path):
                if not swapped:
                    swapped = True
                    return mock.Mock(st_mode=_stat.S_IFDIR | 0o755, st_dev=1, st_ino=20)
                return mock.Mock(st_mode=_stat.S_IFLNK | 0o777, st_dev=1, st_ino=99)
            if norm == os.path.normcase(child_path):
                child_lstat_seen = True
                return mock.Mock(st_mode=_stat.S_IFREG | 0o644, st_dev=2, st_ino=30)
            raise FileNotFoundError(path)

        def fake_realpath(path):
            norm = os.path.normcase(path)
            if norm == os.path.normcase(home_real):
                return home_real
            if norm == os.path.normcase(notes_path):
                return "/outside/dir" if swapped else notes_path
            return path

        with mock.patch.object(post_queue.os, "supports_dir_fd", set()), \
                mock.patch.object(post_queue.os, "lstat", side_effect=fake_lstat), \
                mock.patch.object(post_queue.os.path, "realpath", side_effect=fake_realpath):
            self.assertIs(post_queue.ref_resolves("notes/secret.md", home_real), False)
        self.assertTrue(swapped)
        self.assertFalse(child_lstat_seen)

    def test_missing_queue_file_reports_missing_and_empty_queue_omits_missing_flag(self):
        self.assertFalse(self.queue.exists())
        code, data, err = self.run_tool("status", "--now", T1)
        self.assertEqual(code, 0, err)
        self.assertFalse(self.queue.exists())
        self.assertEqual(data["queue_file"], "missing")
        self.assertEqual(data["depth"], 0)
        self.assertEqual(data["unresolved"], 0)
        self.assertIsNone(data["next"])
        self.assertIsNone(data["oldest_due_age_h"])
        self.assertEqual(data["entries"], [])
        self.assertTrue(all(v == 0 for v in data["by_state"].values()))
        self.assertEqual(json.loads(self.work_status.read_text(encoding="utf-8")), data)

        # An existing empty queue is distinct from a missing queue file.
        self.queue.write_text("", encoding="utf-8")
        code2, data2, err2 = self.run_tool("status", "--now", T1)
        self.assertEqual(code2, 0, err2)
        self.assertNotIn("queue_file", data2)
        self.assertEqual(data2["depth"], 0)

    def test_malformed_queue_or_missing_ref_or_time_exits_2_and_keeps_previous_work_file(self):
        previous = {"depth": 99, "generated": T0}
        self.work_status.write_text(json.dumps(previous) + "\n", encoding="utf-8")
        previous_bytes = self.work_status.read_bytes()

        cases = [
            "not valid json",
            '{"id": "huge", "ref": "notes/a.md", "added": "' + T0 + '", "priority": ' + ("9" * 5000) + ', "status": "queued"}',
            json.dumps({"id": "a1", "added": T0, "status": "queued"}),  # missing ref
            json.dumps({"id": "a2", "ref": "notes/a.md", "status": "queued"}),  # missing time
            json.dumps({"id": "a3", "ref": "notes/a.md", "added": "not-a-time", "status": "queued"}),
            json.dumps({"id": "a4", "ref": "notes/a.md", "added": T0, "expires": "not-a-time", "status": "queued"}),
            json.dumps({"id": "a5", "ref": "notes/a.md", "added": T0, "next_try": "not-a-time", "status": "queued"}),
        ]
        for raw in cases:
            with self.subTest(raw=raw[:80]):
                self.write_rows([raw])
                code, data, err = self.run_tool("status", "--now", T1)
                self.assertEqual(code, 2)
                self.assertIsNone(data)
                self.assertTrue(err.strip())
                self.assertEqual(self.work_status.read_bytes(), previous_bytes)

    def test_status_rejects_collision_between_queue_and_report_paths(self):
        colliding = self.home / "work" / "post-queue-status.json"
        row = post_queue.new_entry("notes/keep.md", 0, None, post_queue.parse_time(T0))
        colliding.write_text(json.dumps(row, sort_keys=True) + "\n", encoding="utf-8")
        before_bytes = colliding.read_bytes()

        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TEENY_CLI", None)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = post_queue.main(["--queue", str(colliding), "status", "--now", T1])
        self.assertEqual(code, 2)
        self.assertEqual(out.getvalue().strip(), "")
        self.assertIn("collides", err.getvalue())
        self.assertEqual(colliding.read_bytes(), before_bytes)

    def test_status_waits_for_existing_queue_lock(self):
        (self.home / "notes" / "after-lock.md").write_text("ok\n", encoding="utf-8")
        lock_path = str(self.queue) + ".lock"
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)

        result: dict[str, object] = {}

        def run_status():
            result["out"] = self.run_tool("status", "--now", T2)

        worker = threading.Thread(target=run_status)
        worker.start()
        time.sleep(0.08)
        self.assertTrue(worker.is_alive())

        # Finish writing the queue before releasing the lock; status must see this row.
        row = post_queue.new_entry("notes/after-lock.md", 0, None, post_queue.parse_time(T0))
        self.write_rows([row])
        os.close(fd)
        worker.join(timeout=5)
        self.assertFalse(worker.is_alive())
        code, data, err = result["out"]
        self.assertEqual(code, 0, err)
        self.assertEqual(data["depth"], 1)
        self.assertEqual(data["next"], "notes/after-lock.md")

    def test_unwritable_work_file_exits_3_and_leaves_queue_untouched(self):
        # Include an already-expired entry so we also prove the queue file is
        # not rewritten if writing post-queue-status.json fails.
        expiring = post_queue.new_entry("notes/exp.md", 0, post_queue.parse_time(T1), post_queue.parse_time(T0))
        self.write_rows([expiring])
        before_bytes = self.queue.read_bytes()
        self.work_status.mkdir()

        code, data, err = self.run_tool("status", "--now", T2)
        self.assertEqual(code, 3)
        self.assertIsNone(data)
        self.assertIn("cannot write", err)
        self.assertEqual(self.queue.read_bytes(), before_bytes)

    def test_next_pick_matches_cmd_next_priority_and_depth_counts_non_terminal_states(self):
        old_thought = post_queue.new_entry("notes/old.md", 10, None, post_queue.parse_time(T0))
        release = post_queue.new_entry("notes/rel.md", 0, None, post_queue.parse_time(T1), kind="release")
        future = post_queue.new_entry("notes/future.md", 0, None, post_queue.parse_time(T0), ready=post_queue.parse_time(T3))
        rewrite = post_queue.new_entry("notes/rewrite.md", 0, None, post_queue.parse_time(T0))
        rewrite["status"] = "needs-rewrite"
        self.write_rows([old_thought, release, future, rewrite])

        code, data, err = self.run_tool("status", "--now", T2)
        self.assertEqual(code, 0, err)
        self.assertEqual(data["next"], "notes/rel.md")
        self.assertEqual(data["by_state"]["due"], 2)
        self.assertEqual(data["by_state"]["queued"], 1)
        self.assertEqual(data["by_state"]["needs-rewrite"], 1)
        self.assertEqual(data["depth"], 4)

    def test_status_rejects_bad_arguments(self):
        for bad in (["status", "not-a-time"], ["status", "--now", T1, T2], ["status", T1, T2]):
            with self.subTest(bad=bad):
                code, data, err = self.run_tool(*bad)
                self.assertEqual(code, 1)
                self.assertIsNone(data)
                self.assertTrue(err.strip())

    def test_cron_schedules_post_queue_status_daily(self):
        jobs = tomllib.loads((REPO / "brain" / "cron.toml").read_text(encoding="utf-8"))["jobs"]
        self.assertIn("post-queue-status", jobs)
        job = jobs["post-queue-status"]
        self.assertTrue(job.get("enabled", True))
        self.assertEqual(job["schedule"], "40 9 * * *")
        self.assertEqual(job.get("tz", "UTC"), "UTC")
        self.assertEqual(job["command"], "bin/box post-queue status")
        arch = (REPO / "docs" / "architecture.md").read_text(encoding="utf-8")
        self.assertIn("post-queue-status", arch)


if __name__ == "__main__":
    unittest.main()
