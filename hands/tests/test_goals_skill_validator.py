"""Tests for teeny_hands.goals_skillcheck validator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.goals_skillcheck import (  # noqa: E402
    ALLOWED_FLAGS,
    DAILY_GOAL_TARGET,
    classify_goals_verb,
    evaluate_goal_room,
    validate_propose_payload,
)


class GoalsSkillValidatorTests(unittest.TestCase):
    def test_classify_goals_verbs_marks_check_as_scheduled_job(self):
        self.assertEqual(DAILY_GOAL_TARGET, 3)
        self.assertIn("--source", ALLOWED_FLAGS)
        self.assertEqual(classify_goals_verb("propose"), {"verb": "propose", "kind": "A", "mind_callable": True})
        self.assertEqual(classify_goals_verb("room"), {"verb": "room", "kind": "R", "mind_callable": True})
        self.assertEqual(classify_goals_verb("check"), {"verb": "check", "kind": "J", "mind_callable": False})
        with self.assertRaises(ValueError):
            classify_goals_verb("drop")

    def test_evaluate_goal_room_skips_at_or_above_target(self):
        under = evaluate_goal_room(1, income_open=1)
        self.assertFalse(under["skip_turn"])
        self.assertEqual(under["room"], 2)
        self.assertEqual(under["target"], 3)

        full = evaluate_goal_room(3, income_open=1)
        self.assertTrue(full["skip_turn"])
        self.assertIn("why", full)
        self.assertNotIn("room", full)
        with self.assertRaises(ValueError):
            evaluate_goal_room(True)

    def test_validate_propose_payload_checks_required_fields_and_check_spec(self):
        good = validate_propose_payload(
            {
                "instruction": "ship 2 merged PRs",
                "component": "hands",
                "channel": "github",
                "family": "code",
                "deadline_days": 7,
                "check": {"kind": "metric_delta", "params": {"min": 2}},
                "why": "grow capability",
            }
        )
        self.assertTrue(good["ok"])

        bad = validate_propose_payload(
            {
                "instruction": "",
                "component": "hands",
                "channel": "github",
                "family": "code",
                "deadline_days": True,
                "check": {"kind": "", "params": []},
                "why": 123,
            }
        )
        self.assertFalse(bad["ok"])
        for err in ("missing_instruction", "invalid_deadline_days", "missing_check_kind", "invalid_check_params", "invalid_why"):
            self.assertIn(err, bad["errors"])


if __name__ == "__main__":
    unittest.main()
