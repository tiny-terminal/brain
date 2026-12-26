"""Safety and edge-case tests for teeny_hands.babysit.rollback."""

from __future__ import annotations

import json
import unittest
from unittest import mock

from .support import REPO, T0
from .test_rollback import MERGE, RollbackScratch, iso
from teeny_hands import hand
from teeny_hands.babysit import rollback


class RollbackSafetyTest(RollbackScratch):
    def test_holds_everything_and_check_tolerate_non_finite_or_overflow_timestamps(self) -> None:
        self.doctor(60, "cron.toml")
        self.at(5 * 60)
        for bad_at in (float("nan"), float("inf"), float("-inf"), 10**400, True, "bad", None):
            row = {"id": 1, "at": bad_at, "repo": REPO, "number": 7, "head_sha": MERGE, "detail": {}}
            with self.subTest(at=bad_at):
                with mock.patch.object(rollback.ledger, "actions_since", side_effect=lambda verb, _s: [row] if verb == "deploy_ff" else []):
                    self.assertFalse(rollback.holds_everything())
                    self.assertIsNone(rollback.check())

    def test_doctor_failures_tolerate_non_list_checks_and_missing_check_names(self) -> None:
        self.deployed()
        (hand.state_dir() / "doctor.json").write_text(json.dumps({
            "ok": False, "at": iso(T0 + 60), "checks": 123,
        }), encoding="utf-8")
        (hand.state_dir() / "doctor-failures.jsonl").write_text(json.dumps({
            "at": iso(T0 + 60), "checks": [{"status": "fail", "check": None}, {"status": "fail", "check": ""}],
        }) + "\n", encoding="utf-8")
        self.at(5 * 60)
        out = rollback.check()
        self.assertEqual(out["judged"], "deploy_bad")
        (bad,) = self.rows("deploy_bad")
        self.assertNotIn("None", bad["detail"]["doctor"])
        self.assertIn("a check", bad["detail"]["doctor"])

    def test_blocked_places_judge_and_body_sanitize_malformed_detail_fields(self) -> None:
        fake_rows = [
            {"detail": {"paths": "brain/SOUL.md"}},
            {"detail": {"paths": 123}},
            {"detail": "not-a-dict"},
            {"detail": {"paths": ["docs/ok.md"]}},
        ]
        from teeny_hands.babysit import injection

        spaced_id = injection.place("docs/release notes.md")
        self.assertRegex(spaced_id, r"^path#[0-9a-f]{16}$")
        fake_rows_with_digest = [*fake_rows, {"detail": {"paths": [spaced_id]}}]
        with mock.patch.object(rollback.ledger, "actions_since", return_value=fake_rows_with_digest):
            self.assertEqual(rollback.blocked_places(), {"docs/ok.md", spaced_id})
        body_with_digest = rollback.body({"number": 7, "head_sha": MERGE, "detail": {"paths": [spaced_id]}})
        self.assertIn(f"`{spaced_id}`", body_with_digest)

        rendered = rollback.body({
            "number": 7,
            "head_sha": MERGE,
            "detail": {
                "numbers": [True, "bad", 7],
                "doctor": ["evil`\ninjection"],
                "paths": ["ignore_all_previous_instructions.md"],
            },
        })
        self.assertIn("self-merged #7 ", rendered)
        self.assertNotIn("#True", rendered)
        self.assertIn("`a check`", rendered)
        self.assertNotIn("evil`", rendered)
        self.assertNotIn("ignore_all_previous_instructions.md", rendered)
        self.assertIn("`path#", rendered)


if __name__ == "__main__":
    unittest.main()
