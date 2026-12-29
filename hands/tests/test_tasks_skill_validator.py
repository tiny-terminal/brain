"""Tests for teeny_hands.tasks_skillcheck validator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.tasks_skillcheck import (  # noqa: E402
    MAX_TASKS_LIMIT,
    TASK_OUTCOMES,
    TASK_STATUSES,
    classify_tasks_verb,
    validate_tasks_command,
    validate_tasks_done_payload,
)


class TasksSkillValidatorTests(unittest.TestCase):
    def test_verb_classification_and_constants(self):
        self.assertEqual(MAX_TASKS_LIMIT, 500)
        self.assertIn("needs_human", TASK_STATUSES)
        self.assertIn("needs_code", TASK_OUTCOMES)
        self.assertEqual(classify_tasks_verb("add"), "A")
        self.assertEqual(classify_tasks_verb("resolve"), "O")
        self.assertEqual(classify_tasks_verb("desk"), "J")
        self.assertEqual(classify_tasks_verb("accounts"), "R")
        with self.assertRaises(ValueError):
            classify_tasks_verb("drop")

    def test_validate_tasks_command_blocks_operator_and_job_verbs(self):
        self.assertTrue(validate_tasks_command("hands/tasks list --status needs_human --limit 500")["ok"])
        self.assertTrue(validate_tasks_command("hands/tasks add --source wander")["ok"])
        self.assertTrue(validate_tasks_command("hands/tasks accounts")["ok"])
        self.assertEqual(
            validate_tasks_command("hands/tasks resolve 9 --by-person --note ok")["reason"],
            "operator_only_verb",
        )
        self.assertEqual(validate_tasks_command("hands/tasks desk")["reason"], "job_only_verb")
        self.assertEqual(validate_tasks_command("hands/tasks list --limit 501")["reason"], "invalid_limit")
        self.assertEqual(validate_tasks_command("hands/tasks done # --help")["reason"], "unsupported_shell_syntax")

    def test_validate_tasks_done_payload_rejects_secret_fields_in_account(self):
        self.assertTrue(
            validate_tasks_done_payload({
                "task_id": 12,
                "outcome": "ok",
                "notes": "Signed up cleanly",
                "account": {"handle": "teeny_bot"},
            })["ok"]
        )
        leaked = validate_tasks_done_payload({
            "task_id": 12,
            "outcome": "ok",
            "notes": "Signed up",
            "account": {"handle": "teeny_bot", "password": "nope"},
        })
        self.assertFalse(leaked["ok"])
        self.assertIn("invalid_account_object", leaked["errors"])


if __name__ == "__main__":
    unittest.main()
