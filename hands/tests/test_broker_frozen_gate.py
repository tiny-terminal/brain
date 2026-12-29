"""Broker frozen-draft gate (`MIND_FROZEN_GATE`, issue #4308)."""

from __future__ import annotations

import io
import json
import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(HERE.parent / "lib"))

import broker  # noqa: E402
import cycle  # noqa: E402
import test_broker_asks as tba  # noqa: E402
from teeny_hands import hand  # noqa: E402


def _iso_at(epoch: float) -> str:
    import datetime as dt

    return dt.datetime.fromtimestamp(epoch, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _issue(
    number: int,
    *,
    created_at: float,
    good_first: bool = False,
    frozen: bool = False,
    assignees: list[dict] | None = None,
    comments: list[dict] | None = None,
    linked_prs: list[dict] | None = None,
) -> dict:
    labels = [{"name": "evolve:cycle"}]
    if good_first:
        labels.append({"name": "good first issue"})
    if frozen:
        labels.append({"name": "evolve:frozen"})
    return {
        "number": number,
        "title": f"Cycle issue #{number}",
        "labels": labels,
        "assignees": assignees or [],
        "createdAt": _iso_at(created_at),
        "comments": comments or [],
        "closedByPullRequestsReferences": linked_prs or [],
    }


class BrokerFrozenGateTest(tba.AskCase):
    """End-to-end and unit checks for the broker's frozen-draft gate."""

    def edit_frozen(self, body_line: str = "checked"):
        self.edited()
        (self.tree / "bin" / "doctor").write_text(f"#!/bin/sh\necho {body_line}\n")

    def route_issues(self, issues: list[dict]):
        self.gh.route("GET", "/repos/tiny-terminal/brain/issues", issues)

    def test_refuses_frozen_draft_when_claimable_ask_waits_and_no_nonfrozen_pr_today_ranking_gfi_first(self):
        rid = self.asked()
        # T0 is now; >72h ago clears good first issue (72h) and default (24h).
        old = tba.tb.T0 - 100 * 3600
        self.route_issues([
            _issue(3910, created_at=old),
            _issue(4129, created_at=old, good_first=True),
            _issue(4128, created_at=old, good_first=True),
        ])
        self.start(MIND_PRS_PER_DAY="3", MIND_FROZEN_PRS_PER_DAY="2")
        self.edit_frozen()
        code, out = self.pr(request=rid)
        self.assertEqual(code, 403, out)
        self.assertEqual(out["status"], "refused")
        self.assertIs(out["ok"], False)
        self.assertEqual(out["refused"], "buildable_ask_waiting")
        self.assertEqual(out["pick"], 4128)
        self.assertEqual(out["waiting"], [4128, 4129, 3910])
        self.assertEqual(
            out["hint"],
            "open a PR for #4128 first; a frozen draft is allowed after one non-frozen PR today",
        )
        # Named ask must NOT be marked needs_person when refused by the gate.
        row = self.ask_row(rid)
        self.assertNotEqual(row["status"], "needs_person")
        self.assertIsNone(row["pr"])
        self.assertEqual(self.opened(), [])

    def test_allows_frozen_draft_after_one_nonfrozen_pr_opened_today_and_enforces_daily_frozen_cap(self):
        old = tba.tb.T0 - 100 * 3600
        self.route_issues([_issue(4128, created_at=old, good_first=True)])
        self.start(MIND_PRS_PER_DAY="3", MIND_FROZEN_PRS_PER_DAY="1")

        # Non-frozen PR is never refused by the gate and leaves normal output unchanged.
        self.edited("# soul\nfirst non-frozen pr\n")
        code1, out1 = self.pr(slug="plain-first")
        self.assertEqual((code1, out1["status"]), (200, "ok"), out1)
        self.assertNotIn("gate", out1)
        self.assertNotIn("gate_reason", out1)
        self.assertEqual(self.prs_today()["count"], 1)

        # Now _prs_today(frozen=False) is 1: frozen draft is allowed with gate_reason nonfrozen_today.
        self.edit_frozen("after-nonfrozen")
        code2, out2 = self.pr(slug="frozen-after")
        self.assertEqual((code2, out2["status"]), (200, "ok"), out2)
        self.assertTrue(out2["draft"])
        self.assertEqual((out2["gate"], out2["gate_reason"]), ("open", "nonfrozen_today"))

        # MIND_FROZEN_PRS_PER_DAY still refuses a second frozen draft on top of the gate.
        self.edit_frozen("second-frozen")
        code3, out3 = self.pr(slug="frozen-second")
        self.assertEqual((code3, out3["status"]), (403, "refused"), out3)
        self.assertIn("MIND_FROZEN_PRS_PER_DAY", out3["reason"])

    def test_nonfrozen_open_and_update_skip_gate_even_while_claimable_ask_waits(self):
        old = tba.tb.T0 - 100 * 3600
        self.route_issues([_issue(4128, created_at=old)])
        self.start(MIND_PRS_PER_DAY="2", MIND_PR_UPDATES_PER_PR="3")

        # Open non-frozen PR while claimable ask waits -> allowed, no gate fields.
        self.edited("# soul\nopen non-frozen\n")
        code, out = self.pr(slug="clean-open")
        self.assertEqual((code, out["status"]), (200, "ok"), out)
        self.assertNotIn("gate", out)
        self.assertNotIn("gate_reason", out)

        # Update that open PR -> allowed, no gate fields.
        head = self.branch_on_origin("clean-open")
        self.github_has(number=3, sha=head, branch="teeny/mind-clean-open")
        rc, r_out = self.post("/repo", {"pr": 3})
        self.assertEqual((rc, r_out["status"]), (200, "ok"), r_out)
        (self.tree / "brain" / "SOUL.md").write_text("# soul\nupdated non-frozen\n")
        uc, u_out = self.post("/pr", {"pr": 3})
        self.assertEqual((uc, u_out["status"]), (200, "ok"), u_out)
        self.assertTrue(u_out["updated"])
        self.assertNotIn("gate", u_out)
        self.assertNotIn("gate_reason", u_out)

    def test_only_frozen_assigned_in_claim_window_or_linked_pr_issues_allow_with_none_claimable(self):
        # Default CLAIM_HOURS is 24h, good first issue is 72h.
        self.route_issues([
            _issue(4101, created_at=tba.tb.T0 - 10 * 3600),  # inside 24h default claim window
            _issue(4102, created_at=tba.tb.T0 - 48 * 3600, good_first=True),  # inside 72h GFI claim window
            _issue(4103, created_at=tba.tb.T0 - 100 * 3600, frozen=True),  # frozen
            _issue(4104, created_at=tba.tb.T0 - 100 * 3600, assignees=[{"login": "alice"}]),  # assigned
            _issue(4105, created_at=tba.tb.T0 - 100 * 3600, linked_prs=[{"number": 4500}]),  # linked PR
        ])
        self.start(MIND_PRS_PER_DAY="2", MIND_FROZEN_PRS_PER_DAY="1")
        self.edit_frozen("none-claimable")
        code, out = self.pr(slug="frozen-none-claimable")
        self.assertEqual((code, out["status"]), (200, "ok"), out)
        self.assertTrue(out["draft"])
        self.assertEqual((out["gate"], out["gate_reason"]), ("open", "none_claimable"))

    def test_mind_frozen_gate_zero_disables_gate(self):
        old = tba.tb.T0 - 100 * 3600
        self.route_issues([_issue(4128, created_at=old)])
        self.start(MIND_PRS_PER_DAY="2", MIND_FROZEN_PRS_PER_DAY="1", MIND_FROZEN_GATE="0")
        self.edit_frozen("gate-off")
        code, out = self.pr(slug="frozen-gate-off")
        self.assertEqual((code, out["status"]), (200, "ok"), out)
        self.assertTrue(out["draft"])
        self.assertEqual((out["gate"], out["gate_reason"]), ("open", "disabled"))

    def test_in_process_failure_modes_timeout_prs_today_error_and_invalid_setting(self):
        # Verify in-process broker.pr() behavior for open_cycle_issues error/timeout,
        # _prs_today(frozen=False) error, and invalid MIND_FROZEN_GATE value.
        self.settings(MIND_PRS_PER_DAY="2", MIND_FROZEN_PRS_PER_DAY="3", MIND_FROZEN_GATE="banana")
        env_patch = mock.patch.dict(os.environ, {"TEENY_ROOT": str(self.root), "TEENY_NOW": str(tba.tb.T0)})
        with env_patch:
            hand._ENV_CACHE = None
            try:
                # 1. Invalid MIND_FROZEN_GATE logs one warning and treats as 1.
                err = io.StringIO()
                with mock.patch("sys.stderr", err):
                    self.assertTrue(broker._frozen_gate_on())
                warnings = [l for l in err.getvalue().splitlines() if l.strip()]
                self.assertEqual(len(warnings), 1)
                self.assertIn("MIND_FROZEN_GATE", warnings[0])

                def fake_ship(slug, title, body_text, allow=None, pr=None):
                    allow("frozen", None)
                    return {
                        "dry_run": True,
                        "branch": f"teeny/frozen-{slug}",
                        "frozen": ["bin/doctor (bin/**)"],
                        "draft": True,
                    }

                # 2. open_cycle_issues raises -> fail open with read_failed and log one line.
                err = io.StringIO()
                with (
                    mock.patch.object(broker.mindclone, "ship", side_effect=fake_ship),
                    mock.patch.object(cycle, "open_cycle_issues", side_effect=RuntimeError("gh down")),
                    mock.patch("sys.stderr", err),
                ):
                    hand._ENV_CACHE = None
                    (self.root / "secrets" / "teeny.env").write_text(
                        "MIND=1\nMIND_PRS_PER_DAY=2\nMIND_FROZEN_PRS_PER_DAY=2\nMIND_FROZEN_GATE=1\n"
                    )
                    ans = broker.pr({"branch": "f1", "title": "t", "body": "b"}, {})
                self.assertEqual((ans["status"], ans["gate"], ans["gate_reason"]), ("ok", "open", "read_failed"))
                self.assertEqual(len([l for l in err.getvalue().splitlines() if l.strip()]), 1)

                # 3. open_cycle_issues exceeds timeout (>15s, tested with patched 0.05s threshold) -> fail open read_failed.
                err = io.StringIO()

                def slow_issues(_gh):
                    time.sleep(0.2)
                    return []

                with (
                    mock.patch.object(broker, "FROZEN_GATE_TIMEOUT_SECS", 0.05),
                    mock.patch.object(broker.mindclone, "ship", side_effect=fake_ship),
                    mock.patch.object(cycle, "open_cycle_issues", side_effect=slow_issues),
                    mock.patch("sys.stderr", err),
                ):
                    ans = broker.pr({"branch": "f2", "title": "t", "body": "b"}, {})
                self.assertEqual((ans["status"], ans["gate"], ans["gate_reason"]), ("ok", "open", "read_failed"))
                self.assertEqual(len([l for l in err.getvalue().splitlines() if l.strip()]), 1)

                # 4. _prs_today(frozen=False) raises -> fail open with read_failed and log error.
                err = io.StringIO()
                real_prs_today = broker._prs_today

                def flaky_prs_today(frozen: bool = False):
                    if not frozen:
                        raise OSError("corrupt prs-opened")
                    return real_prs_today(frozen=True)

                with (
                    mock.patch.object(broker.mindclone, "ship", side_effect=fake_ship),
                    mock.patch.object(broker, "_prs_today", side_effect=flaky_prs_today),
                    mock.patch("sys.stderr", err),
                ):
                    ans = broker.pr({"branch": "f3", "title": "t", "body": "b"}, {})
                self.assertEqual((ans["status"], ans["gate"], ans["gate_reason"]), ("ok", "open", "read_failed"))
                self.assertEqual(len([l for l in err.getvalue().splitlines() if l.strip()]), 1)
            finally:
                hand._ENV_CACHE = None

    def test_docs_describe_gate_setting_and_fail_open_rule(self):
        docs = (REPO / "docs" / "mind.md").read_text(encoding="utf-8")
        for token in ("MIND_FROZEN_GATE", "buildable_ask_waiting", "read_failed", "15 seconds"):
            self.assertIn(token, docs)


if __name__ == "__main__":
    unittest.main()
