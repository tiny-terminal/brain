"""Tests for outside:flood labelling on one-author PR floods (#4098)."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from babysit.support import DIARY, HEAD, REPO, T0
from babysit.test_actions import WriteScratch
from teeny_hands import hand
from teeny_hands.babysit import actions, audit, ledger


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class FloodLabelTest(WriteScratch):
    def setUp(self) -> None:
        super().setUp()
        self.gh.route("GET", f"/repos/{DIARY}/pulls", [])

    def _route_pr(self, number: int, author: str, created_at: str | None, state: str = "open",
                  labels: list[str] | None = None) -> dict:
        self.pull_request(number=number, author=author, state=state, labels=labels or [], reviews=[])
        raw = {
            "number": number,
            "user": {"login": author},
            "state": state,
            "created_at": created_at,
            "head": {"sha": HEAD, "ref": f"b-{number}", "repo": {"full_name": f"{author}/brain"}},
            "base": {"ref": "main", "sha": "b" * 40, "repo": {"full_name": REPO}},
            "labels": [{"name": n} for n in (labels or [])],
        }
        self.gh.route("POST", f"/repos/{REPO}/issues/{number}/labels", [{"name": "outside:flood"}])
        self.gh.route("POST", f"/repos/{REPO}/issues/{number}/comments", {"id": number, "html_url": f"https://github.com/c/{number}"})
        return raw

    def _action_rows(self, verb: str) -> list[dict]:
        conn = ledger.connect()
        try:
            rows = conn.execute("SELECT number, detail FROM babysit_actions WHERE verb = ? ORDER BY id", (verb,)).fetchall()
        finally:
            conn.close()
        return [{"number": r["number"], **json.loads(r["detail"])} for r in rows]

    def test_six_stranger_prs_in_24h_get_outside_flood_and_one_daily_row(self):
        self.configure(BABYSIT="1")
        all_prs = [
            self._route_pr(100 + i, "flooder", _iso(T0 - i * 1800), state="open" if i < 2 else "closed")
            for i in range(6)
        ]
        open_prs = [p for p in all_prs if p["state"] == "open"]
        self.gh.route("GET", f"/repos/{REPO}/pulls", open_prs, when=lambda s: s.query.get("state") == "open")
        self.gh.route("GET", f"/repos/{REPO}/pulls", all_prs, when=lambda s: s.query.get("state") == "all")

        out = actions.sweep()
        self.assertEqual(out["errors"], [])
        for num in (100, 101):
            posts = self.gh.requests("POST", f"/repos/{REPO}/issues/{num}/labels")
            sent = [lbl for req in posts for lbl in json.loads(req.body)["labels"]]
            self.assertIn("outside:flood", sent)
        self.assertEqual(self.gh.requests("PUT"), [])
        rows = self._action_rows("flood_labelled")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["action"], "flood_labelled")
        self.assertEqual(rows[0]["author_tier"], "stranger")
        self.assertEqual(rows[0]["count"], 6)
        self.assertEqual(rows[0]["prs"], [100, 101])

    def test_five_stranger_prs_and_teeny_or_operator_never_get_outside_flood(self):
        self.configure(BABYSIT="1")
        stranger_5 = [self._route_pr(200 + i, "normal_user", _iso(T0 - i * 600)) for i in range(5)]
        op_7 = [self._route_pr(300 + i, "senamakel", _iso(T0 - i * 600)) for i in range(7)]
        teeny_7 = [self._route_pr(400 + i, "tiny-terminal", _iso(T0 - i * 600)) for i in range(7)]
        combined = stranger_5[:1] + op_7[:1] + teeny_7[:1]
        all_prs = stranger_5 + op_7 + teeny_7
        self.gh.route("GET", f"/repos/{REPO}/pulls", combined, when=lambda s: s.query.get("state") == "open")
        self.gh.route("GET", f"/repos/{REPO}/pulls", all_prs, when=lambda s: s.query.get("state") == "all")

        actions.sweep()
        for num in (200, 300, 400):
            posts = self.gh.requests("POST", f"/repos/{REPO}/issues/{num}/labels")
            sent = [lbl for req in posts for lbl in json.loads(req.body)["labels"]]
            self.assertNotIn("outside:flood", sent)
        self.assertEqual(self._action_rows("flood_labelled"), [])

    def test_existing_labels_for_unchanged_without_flooding(self):
        sample = {"verdict": "needs_review", "findings": [{"rule": "frozen"}], "injections": 1}
        self.assertEqual(actions.labels_for(sample), ["babysit:needs-review", "prompt-injection", "frozen-path"])

    def test_missing_or_malformed_created_at_is_ignored(self):
        prs = [
            {"number": 1, "author": "rando", "created_at": _iso(T0 - 60)},
            {"number": 2, "author": "rando", "created_at": _iso(T0 - 120)},
            {"number": 3, "author": "rando", "created_at": _iso(T0 - 180)},
            {"number": 4, "author": "rando", "created_at": _iso(T0 - 240)},
            {"number": 5, "author": "rando", "created_at": _iso(T0 - 300)},
            {"number": 6, "author": "rando", "created_at": None},
            {"number": 7, "author": "rando", "created_at": "not-a-timestamp"},
        ]
        self.assertEqual(audit.flood_authors(prs, T0), {})

    def test_tier_lookup_failure_does_not_count_author_as_outside(self):
        prs = [{"number": i, "author": "maybe_maint", "created_at": _iso(T0 - i * 60)} for i in range(1, 8)]

        def broken_tier(_login: str) -> str:
            raise RuntimeError("github 502")

        self.assertEqual(audit.flood_authors(prs, T0, tier_of=broken_tier), {})

    def test_failed_add_labels_records_flood_label_failed_and_retries_next_run(self):
        self.configure(BABYSIT="1")
        all_prs = [
            self._route_pr(500 + i, "flooder2", _iso(T0 - i * 600), state="open" if i == 0 else "closed")
            for i in range(6)
        ]
        self.gh.route("GET", f"/repos/{REPO}/pulls", all_prs[:1], when=lambda s: s.query.get("state") == "open")
        self.gh.route("GET", f"/repos/{REPO}/pulls", all_prs, when=lambda s: s.query.get("state") == "all")
        self.gh.route("POST", f"/repos/{REPO}/issues/500/labels", {"message": "boom"}, status=500)

        first = actions.sweep()
        self.assertIn("audited", first)
        failed = self._action_rows("flood_label_failed")
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]["pr"], 500)

        self.gh.route("POST", f"/repos/{REPO}/issues/500/labels", [{"name": "outside:flood"}], status=200)
        actions.sweep()
        labelled = self._action_rows("flood_labelled")
        self.assertEqual(len(labelled), 1)
        self.assertEqual(labelled[0]["prs"], [500])

    def test_already_labelled_pr_is_not_relabelled_or_rerecorded(self):
        self.configure(BABYSIT="1")
        all_prs = [
            self._route_pr(600 + i, "flooder3", _iso(T0 - i * 600),
                           state="open" if i == 0 else "closed",
                           labels=["outside:flood", "babysit:needs-review"] if i == 0 else [])
            for i in range(6)
        ]
        self.gh.route("GET", f"/repos/{REPO}/pulls", all_prs[:1], when=lambda s: s.query.get("state") == "open")
        self.gh.route("GET", f"/repos/{REPO}/pulls", all_prs, when=lambda s: s.query.get("state") == "all")

        actions.sweep()
        sent = [lbl for req in self.gh.requests("POST", f"/repos/{REPO}/issues/600/labels") for lbl in json.loads(req.body)["labels"]]
        self.assertNotIn("outside:flood", sent)
        self.assertEqual(self._action_rows("flood_labelled"), [])

    def test_overlapping_babysit_sweep_holds_lock(self):
        with hand.lock("babysit-sweep", timeout=0):
            with self.assertRaises(hand.HandError):
                actions.sweep()
