"""Tests for home/tools/post-queue/run.py (issue #839).

The tool is loaded from source, never imported as a module: its folder name
has a dash. Every test runs the real command entry point against a queue in
a temporary directory, with an explicit --now so no test depends on the
clock.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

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

    # ----- status verb tests -----

    def test_status_missing_queue_reports_depth_zero(self):
        code, data = self.run_tool("status", "--state-home", self.tmp.name, "--now", T0)
        self.assertEqual(code, 0)
        self.assertEqual(data["depth"], 0)
        self.assertEqual(data["by_state"], {"due": 0})
        self.assertEqual(data["oldest_due_age_h"], 0)
        self.assertIsNone(data["next"])
        self.assertEqual(data["unresolved"], 0)
        self.assertEqual(data["entries"], [])
        self.assertEqual(data["queue_file"], "missing")

    def test_status_reports_states_and_due_entries(self):
        due = self.add("notes/due-one.md", now=T0)
        waiting = self.add("notes/waiting-one.md", now=T0)
        self.run_tool("refused", waiting["id"], "--reason", "cap", "--now", T1)
        parked = self.add("notes/parked-one.md", now=T0)
        for _ in range(3):
            self.run_tool("refused", parked["id"], "--reason", "other", "--now", T0)
        sent = self.add("notes/sent-one.md", now=T0)
        self.run_tool("sent", sent["id"], "--now", T1)
        expired = self.add("notes/expired-one.md", "5", expiry=T1, now=T0)
        self.run_tool("next", "--now", T2)

        code, data = self.run_tool("status", "--state-home", self.tmp.name, "--now", T2)
        self.assertEqual(code, 0)
        self.assertEqual(data["depth"], 2)  # due-one(queued) + waiting-one(waiting) = 2, not sent/expired/parked
        # due: due-one(queued) + waiting-one(waiting after cap) = 2 due entries
        # parked: 1, sent: 1, expired: 1
        self.assertEqual(data["by_state"]["queued"], 1)  # due-one still queued
        self.assertEqual(data["by_state"]["waiting"], 1)  # waiting-one
        self.assertEqual(data["by_state"]["parked"], 1)
        self.assertEqual(data["by_state"]["sent"], 1)
        self.assertEqual(data["by_state"]["expired"], 1)
        self.assertEqual(data["by_state"]["due"], 1)  # only due-one is due at T2
        self.assertEqual(data["unresolved"], 1)  # waiting-one not due yet; due-one unresolved

    def test_status_next_shows_what_next_would_pick(self):
        low = self.add("notes/draft-low.md", "1")
        high = self.add("notes/draft-high.md", "9")
        code, data = self.run_tool("status", "--state-home", self.tmp.name, "--now", T1)
        self.assertEqual(code, 0)
        self.assertEqual(data["next"], "notes/draft-high.md")
        self.assertEqual(data["depth"], 2)

    def test_status_writes_work_file(self):
        state_home = os.path.join(self.tmp.name, "state", "home")
        self.add("notes/draft.md", now=T0)
        code, _ = self.run_tool("status", "--state-home", state_home, "--now", T0)
        self.assertEqual(code, 0)
        status_path = os.path.join(state_home, "work", "post-queue-status.json")
        self.assertTrue(os.path.exists(status_path))
        with open(status_path, encoding="utf-8") as f:
            written = json.load(f)
        self.assertEqual(written["depth"], 1)
        self.assertEqual(written["next"], "notes/draft.md")

    def test_status_counts_resolved_references(self):
        state_home = os.path.join(self.tmp.name, "state", "home")
        os.makedirs(os.path.join(state_home, "notes"), exist_ok=True)
        # Create a file that a ref points to
        Path(os.path.join(state_home, "notes", "resolved.md")).write_text("x", encoding="utf-8")
        self.add("notes/resolved.md", now=T0)
        self.add("notes/unresolved.md", now=T0)
        code, data = self.run_tool("status", "--state-home", state_home, "--now", T0)
        self.assertEqual(code, 0)
        self.assertEqual(data["unresolved"], 1)
        resolved_entry = [e for e in data["entries"] if e["ref"] == "notes/resolved.md"][0]
        unresolved_entry = [e for e in data["entries"] if e["ref"] == "notes/unresolved.md"][0]
        self.assertTrue(resolved_entry["resolves"])
        self.assertFalse(unresolved_entry["resolves"])

    def test_status_ref_outside_state_home_does_not_resolve(self):
        state_home = os.path.join(self.tmp.name, "state", "home")
        os.makedirs(state_home, exist_ok=True)
        # A ref that escapes state/home/
        self.add("../secrets/key.md", now=T0)
        code, data = self.run_tool("status", "--state-home", state_home, "--now", T0)
        self.assertEqual(code, 0)
        self.assertEqual(data["unresolved"], 1)
        self.assertFalse(data["entries"][0]["resolves"])

    def test_status_oldest_due_age(self):
        self.add("notes/recent.md", ready="2026-12-03T05:00:00Z", now=T0)
        self.add("notes/old.md", ready="2026-12-03T01:00:00Z", now=T0)
        code, data = self.run_tool("status", "--state-home", self.tmp.name, "--now", T1)
        self.assertEqual(code, 0)
        # old.md ready at 01:00, T1 at 07:00 → 6 hours old
        self.assertAlmostEqual(data["oldest_due_age_h"], 6.0, places=1)

    def test_status_empty_queue_is_depth_zero(self):
        Path(self.queue).write_text("", encoding="utf-8")
        code, data = self.run_tool("status", "--state-home", self.tmp.name, "--now", T0)
        self.assertEqual(code, 0)
        self.assertEqual(data["depth"], 0)
        self.assertEqual(data["entries"], [])
        self.assertEqual(data["next"], None)

    def test_status_malformed_row_exits_2_and_keeps_work_file(self):
        state_home = os.path.join(self.tmp.name, "state", "home")
        # Pre-write an existing report
        work_dir = os.path.join(state_home, "work")
        os.makedirs(work_dir, exist_ok=True)
        status_path = os.path.join(work_dir, "post-queue-status.json")
        with open(status_path, "w", encoding="utf-8") as f:
            f.write('{"depth": 5, "by_state": {"queued": 5}}')
        # Malformed row: missing ref
        Path(self.queue).write_text(json.dumps({"id": "a1", "status": "queued", "added": T0}) + "\n", encoding="utf-8")
        code, _ = self.run_tool("status", "--state-home", state_home, "--now", T0)
        self.assertEqual(code, 2)
        # Work file unchanged
        self.assertEqual(Path(status_path).read_text(encoding="utf-8"), '{"depth": 5, "by_state": {"queued": 5}}')

    def test_status_invalid_timestamp_exits_2(self):
        state_home = os.path.join(self.tmp.name, "state", "home")
        Path(self.queue).write_text(json.dumps({"id": "a1", "ref": "notes/a.md", "status": "queued", "added": "garbage"}) + "\n", encoding="utf-8")
        code, _ = self.run_tool("status", "--state-home", state_home, "--now", T0)
        self.assertEqual(code, 2)

    def test_status_missing_ref_exits_2(self):
        state_home = os.path.join(self.tmp.name, "state", "home")
        Path(self.queue).write_text(json.dumps({"id": "a1", "status": "queued", "added": T0}) + "\n", encoding="utf-8")
        code, _ = self.run_tool("status", "--state-home", state_home, "--now", T0)
        self.assertEqual(code, 2)

    def test_status_nul_in_ref_exits_2_and_keeps_work_file(self):
        state_home = os.path.join(self.tmp.name, "state", "home")
        work_dir = os.path.join(state_home, "work")
        os.makedirs(work_dir, exist_ok=True)
        status_path = os.path.join(work_dir, "post-queue-status.json")
        with open(status_path, "w", encoding="utf-8") as f:
            f.write('{"kept": true}')
        row = {"id": "a1", "ref": "notes/a\x00.md", "status": "queued", "added": T0}
        Path(self.queue).write_text(json.dumps(row) + "\n", encoding="utf-8")
        code, _ = self.run_tool("status", "--state-home", state_home, "--now", T0)
        self.assertEqual(code, 2)
        self.assertEqual(Path(status_path).read_text(encoding="utf-8"), '{"kept": true}')

    def test_status_ref_outside_state_home_does_not_resolve(self):
        state_home = os.path.join(self.tmp.name, "state", "home")
        os.makedirs(state_home, exist_ok=True)
        # A ref that escapes state/home/
        self.add("../secrets/key.md", now=T0)
        code, data = self.run_tool("status", "--state-home", state_home, "--now", T0)
        self.assertEqual(code, 0)
        self.assertEqual(data["unresolved"], 1)
        self.assertFalse(data["entries"][0]["resolves"])

    def test_status_preserves_report_on_write_failure(self):
        state_home = os.path.join(self.tmp.name, "state", "home")
        # Make state_home/work a regular file so os.makedirs fails
        work_path = os.path.join(state_home, "work")
        Path(state_home).mkdir(parents=True, exist_ok=True)
        Path(work_path).write_text("not a directory", encoding="utf-8")
        self.add("notes/draft.md", now=T0)
        code, data = self.run_tool("status", "--state-home", state_home, "--now", T0)
        self.assertEqual(code, 3)
        # Queue should still be preserved (entries loaded, expired closed, saved)
        entries = post_queue.load_queue(self.queue)
        self.assertEqual(len(entries), 1)

    def test_status_symlink_escaping_state_home(self):
        state_home = os.path.join(self.tmp.name, "state", "home")
        os.makedirs(os.path.join(state_home, "notes"), exist_ok=True)
        outside = os.path.join(self.tmp.name, "outside.md")
        Path(outside).write_text("x", encoding="utf-8")
        # Create a symlink inside state/home/notes that points outside
        link_path = os.path.join(state_home, "notes", "escape.md")
        os.symlink(outside, link_path)
        self.add("notes/escape.md", now=T0)
        code, data = self.run_tool("status", "--state-home", state_home, "--now", T0)
        self.assertEqual(code, 0)
        self.assertEqual(data["unresolved"], 1)
        self.assertFalse(data["entries"][0]["resolves"])

    def test_status_legacy_entry_without_ready_uses_added(self):
        state_home = os.path.join(self.tmp.name, "state", "home")
        legacy = {"id": "legacy01", "ref": "notes/legacy.md", "priority": 4,
                  "added": T0, "expires": None, "status": "queued",
                  "next_try": None, "refusals": [], "refusal_count": 0}
        Path(self.queue).write_text(json.dumps(legacy) + "\n", encoding="utf-8")
        code, data = self.run_tool("status", "--state-home", state_home, "--now", T1)
        self.assertEqual(code, 0)
        self.assertEqual(data["depth"], 1)
        self.assertEqual(data["next"], "notes/legacy.md")


if __name__ == "__main__":
    unittest.main()
