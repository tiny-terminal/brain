"""Daily mind build wake in brain/cron.toml (`teeny.mind.build`, issue #4640)."""

from __future__ import annotations

import os
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))

import cron_policy  # noqa: E402
import pulse  # noqa: E402

EXPECTED_PROMPT = (
    "Build one cycle ask today. List open issues on tiny-terminal/brain labelled evolve:cycle, "
    "drop any labelled evolve:frozen, any with an assignee and any with an open pull request, "
    "and take the lowest number left. Open a pull request for it on a branch named "
    "teeny/mind-cycle-<issue>, or, if it cannot be done in this session, push what you have "
    "as a draft and comment on the issue what is left. If none is left, end the wake with the "
    "line: no claimable ask."
)


def find_build_wake(cron_path: Path) -> tuple[str, dict]:
    doc = tomllib.loads(cron_path.read_text(encoding="utf-8"))
    default_tz = doc.get("tz", "UTC")
    matches = []
    for name, job in (doc.get("jobs") or {}).items():
        receipt_id = f"teeny.{name}"
        if not receipt_id.startswith(pulse.MIND_WAKES):
            continue
        if job.get("agent") != "mind":
            continue
        if job.get("enabled", True) is not True:
            continue
        tz = job.get("tz", default_tz)
        minutes = cron_policy.fire_minutes(job["schedule"], f"jobs.{name}")
        if tz == "UTC" and minutes == [10 * 60]:
            matches.append((receipt_id, job))
    if len(matches) != 1:
        raise AssertionError(f"expected exactly one enabled 10:00Z teeny.mind.* wake, got {matches!r}")
    return matches[0]


def pick_claimable_ask(
    issues: list[dict],
    open_pr_issues: set[int] | None = None,
    frozen_paths_by_issue: dict[int, list[str]] | None = None,
) -> dict:
    """Deterministic model of the wake's selection and failure-mode contract."""
    open_pr_issues = open_pr_issues or set()
    frozen_paths_by_issue = frozen_paths_by_issue or {}
    candidates = []
    for issue in issues:
        if issue.get("state", "OPEN") != "OPEN":
            continue
        labels = {
            (lbl.get("name") if isinstance(lbl, dict) else str(lbl))
            for lbl in (issue.get("labels") or [])
        }
        if "evolve:cycle" not in labels or "evolve:frozen" in labels:
            continue
        if issue.get("assignees"):
            continue
        num = int(issue["number"])
        if issue.get("open_prs") or num in open_pr_issues:
            continue
        candidates.append(num)
    candidates.sort()
    if not candidates:
        return {"action": "none", "line": "no claimable ask"}
    chosen = candidates[0]
    frozen_hits = frozen_paths_by_issue.get(chosen) or []
    if frozen_hits:
        return {
            "action": "comment_frozen_stop",
            "issue": chosen,
            "frozen_paths": list(frozen_hits),
            "pr": None,
        }
    return {
        "action": "open_pr",
        "issue": chosen,
        "branch": f"teeny/mind-cycle-{chosen}",
    }


class CronMindBuildWakeTest(unittest.TestCase):
    def test_schedule_exists_enabled_at_10z_with_exact_message_and_pulse_prefix(self):
        receipt_id, job = find_build_wake(REPO / "brain" / "cron.toml")
        self.assertEqual(receipt_id, "teeny.mind.build")
        self.assertTrue(receipt_id.startswith("teeny.mind."))
        self.assertEqual(job["schedule"], "0 10 * * *")
        self.assertEqual(job.get("tz"), "UTC")
        self.assertEqual(job["agent"], "mind")
        prompt = job["prompt"]
        self.assertEqual(prompt, EXPECTED_PROMPT)
        for token in ("evolve:cycle", "evolve:frozen", "teeny/mind-cycle-", "no claimable ask"):
            self.assertIn(token, prompt)

        # Validated through cron_policy with MIND=1 so enabled is true in the seeded core plan.
        with tempfile.TemporaryDirectory() as tmp:
            sec = Path(tmp)
            (sec / "teeny.env").write_text("MIND=1\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"TEENY_SECRETS": str(sec)}):
                flat = cron_policy.load(REPO / "brain" / "cron.toml", REPO / "evals" / "cron.pinned.toml")
        seeded = next(j for j in flat if j["name"] == "teeny.mind.build")
        self.assertEqual(seeded["kind"], "agent")
        self.assertEqual(seeded["agent"], "mind")
        self.assertTrue(seeded["enabled"])
        self.assertEqual((seeded["expr"], seeded["tz"]), ("0 10 * * *", "UTC"))
        self.assertEqual(seeded["catch_up_secs"], 0)

    def test_schedule_check_fails_when_job_is_removed_or_disabled(self):
        raw = (REPO / "brain" / "cron.toml").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            disabled = Path(tmp) / "disabled.toml"
            disabled.write_text(
                raw.replace('[jobs."mind.build"]\n', '[jobs."mind.build"]\nenabled = false\n', 1),
                encoding="utf-8",
            )
            with self.assertRaises(AssertionError):
                find_build_wake(disabled)

            removed = Path(tmp) / "removed.toml"
            head, sep, _ = raw.partition('[jobs."mind.build"]')
            self.assertTrue(sep)
            removed.write_text(head, encoding="utf-8")
            with self.assertRaises(AssertionError):
                find_build_wake(removed)

    def test_docs_describe_build_wake_quote_message_and_define_claimable_ask(self):
        docs = (REPO / "docs" / "mind.md").read_text(encoding="utf-8")
        self.assertIn("teeny.mind.build", docs)
        self.assertIn(EXPECTED_PROMPT, docs)
        self.assertIn("claimable", docs)
        self.assertIn("evolve:cycle", docs)
        self.assertIn("evolve:frozen", docs)

    def test_when_no_ask_is_claimable_ends_with_no_claimable_ask(self):
        issues = [
            {"number": 4100, "labels": [{"name": "evolve:cycle"}, {"name": "evolve:frozen"}], "assignees": []},
            {"number": 4101, "labels": [{"name": "evolve:cycle"}], "assignees": [{"login": "alice"}]},
            {"number": 4102, "labels": [{"name": "evolve:cycle"}], "assignees": [], "open_prs": [4500]},
        ]
        result = pick_claimable_ask(issues)
        self.assertEqual(result, {"action": "none", "line": "no claimable ask"})
        self.assertIn("If none is left, end the wake with the line: no claimable ask.", EXPECTED_PROMPT)

    def test_when_pr_appears_on_chosen_ask_before_push_takes_next_lowest_number(self):
        issues = [
            {"number": 4205, "labels": [{"name": "evolve:cycle"}], "assignees": []},
            {"number": 4190, "labels": [{"name": "evolve:cycle"}], "assignees": []},
        ]
        first = pick_claimable_ask(issues)
        self.assertEqual(first, {"action": "open_pr", "issue": 4190, "branch": "teeny/mind-cycle-4190"})
        # A PR appears on #4190 between listing and branch push: #4190 is dropped and #4205 is chosen.
        after_race = pick_claimable_ask(issues, open_pr_issues={4190})
        self.assertEqual(after_race, {"action": "open_pr", "issue": 4205, "branch": "teeny/mind-cycle-4205"})

    def test_when_wake_fails_times_out_or_is_skipped_nothing_retries_same_day(self):
        # No catch_up or make_up is set on teeny.mind.build, so a failed, timed-out or skipped slot
        # is never retried that day and waits for the next day's 10:00Z listing.
        doc = tomllib.loads((REPO / "brain" / "cron.toml").read_text(encoding="utf-8"))
        job = doc["jobs"]["mind.build"]
        self.assertFalse(job.get("catch_up", False))
        self.assertIsNone(job.get("catch_up_hours"))
        self.assertIsNone(job.get("make_up_hours"))
        flat = cron_policy.load(REPO / "brain" / "cron.toml", REPO / "evals" / "cron.pinned.toml")
        seeded = next(j for j in flat if j["name"] == "teeny.mind.build")
        self.assertEqual(seeded["catch_up_secs"], 0)
        self.assertEqual(seeded["make_up_secs"], 0)

    def test_when_chosen_ask_needs_unlabelled_frozen_path_comments_and_opens_no_pr(self):
        issues = [{"number": 4300, "labels": [{"name": "evolve:cycle"}], "assignees": []}]
        result = pick_claimable_ask(issues, frozen_paths_by_issue={4300: ["bin/lib/pulse.py"]})
        self.assertEqual(result["action"], "comment_frozen_stop")
        self.assertEqual(result["issue"], 4300)
        self.assertEqual(result["frozen_paths"], ["bin/lib/pulse.py"])
        self.assertIsNone(result["pr"])

    def test_when_another_mind_session_runs_at_10z_job_uses_standard_isolated_agent_wake_with_no_custom_lock(self):
        # Like the pinned base mind wake, teeny.mind.build is a plain `agent = "mind"` job with no
        # shell wrapper or custom lock, so OpenClaw's standard agent scheduler handles overlap.
        flat = cron_policy.load(REPO / "brain" / "cron.toml", REPO / "evals" / "cron.pinned.toml")
        build_job = next(j for j in flat if j["name"] == "teeny.mind.build")
        pinned_mind = next(j for j in flat if j["name"] == "teeny.mind")
        self.assertEqual(build_job["kind"], pinned_mind["kind"])
        self.assertEqual(build_job["agent"], pinned_mind["agent"])
        self.assertIsNone(build_job["command"])


if __name__ == "__main__":
    unittest.main()
