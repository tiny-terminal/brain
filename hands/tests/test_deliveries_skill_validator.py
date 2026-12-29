"""Tests for teeny_hands.deliveries_skillcheck validator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.deliveries_skillcheck import (  # noqa: E402
    DELIVERY_PLACEHOLDER_RE,
    DELIVERY_STATUSES,
    MAX_FOR_CHARS,
    classify_deliveries_verb,
    interpret_deliveries_exit,
    validate_deliveries_command,
    validate_delivery_cancel_payload,
    validate_delivery_link_payload,
    validate_delivery_open_payload,
)


class DeliveriesSkillValidatorTests(unittest.TestCase):
    def test_verb_classification_and_constants(self) -> None:
        self.assertEqual(DELIVERY_STATUSES, ("asking", "sealed", "cancelled", "purged"))
        self.assertEqual(MAX_FOR_CHARS, 200)
        self.assertIsNotNone(DELIVERY_PLACEHOLDER_RE.fullmatch("{{delivery:12}}"))
        for a_verb in ("open", "link", "cancel"):
            self.assertEqual(classify_deliveries_verb(a_verb), "A")
        self.assertEqual(classify_deliveries_verb("list"), "R")
        self.assertEqual(classify_deliveries_verb("purge"), "J")
        with self.assertRaises(ValueError):
            classify_deliveries_verb("reveal")

    def test_validate_deliveries_command_enforces_mind_exec_fence_and_cli_flags(self) -> None:
        self.assertEqual(validate_deliveries_command("hands/deliveries list")["reason"], "exec_denied_hand")

        lst = validate_deliveries_command("hands/deliveries list --status sealed", caller="job")
        self.assertTrue(lst["ok"])
        self.assertEqual(lst["status"], "sealed")
        self.assertFalse(lst["takes_body"])

        op = validate_deliveries_command("hands/deliveries open", caller="operator")
        self.assertTrue(op["ok"])
        self.assertTrue(op["takes_body"])

        self.assertTrue(validate_deliveries_command("hands/deliveries purge", caller="job")["ok"])
        self.assertEqual(
            validate_deliveries_command("hands/deliveries list --status unknown", caller="job")["reason"],
            "invalid_status",
        )
        self.assertEqual(
            validate_deliveries_command("hands/deliveries open --for cake", caller="operator")["reason"],
            "body_must_use_stdin",
        )
        self.assertEqual(
            validate_deliveries_command("DRY_RUN=0 hands/deliveries list", caller="job")["reason"],
            "env_override_forbidden",
        )
        self.assertEqual(
            validate_deliveries_command("hands/deliveries list --deliveries-key=abc", caller="job")["reason"],
            "secret_argument_forbidden",
        )

    def test_payload_validators_and_exit_interpreter(self) -> None:
        self.assertTrue(
            validate_delivery_open_payload({"conversation_id": "12345:67890", "for": "birthday cake"})["ok"]
        )
        bad_open = validate_delivery_open_payload({"conversation_id": " ", "for": "x" * 201, "extra": 1})
        self.assertEqual(
            set(bad_open["errors"]),
            {"unknown_fields", "invalid_conversation_id", "for_too_long"},
        )

        self.assertTrue(validate_delivery_link_payload({"delivery": 3, "job": "14"})["ok"])
        bad_link = validate_delivery_link_payload({"delivery": 0, "job": True})
        self.assertEqual(set(bad_link["errors"]), {"invalid_delivery_id", "invalid_job_id"})

        self.assertTrue(validate_delivery_cancel_payload({"delivery": 5})["ok"])
        self.assertIn("invalid_delivery_id", validate_delivery_cancel_payload({"delivery": -1})["errors"])

        refused = interpret_deliveries_exit(2, {"rule": "already_asking", "refused": "waiting for answer"})
        self.assertEqual(refused["outcome"], "refused")
        self.assertEqual(refused["rule"], "already_asking")
        self.assertEqual(refused["reason"], "waiting for answer")


if __name__ == "__main__":
    unittest.main()
