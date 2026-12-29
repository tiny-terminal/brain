"""Tests for teeny_hands.requests_skillcheck validator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.requests_skillcheck import (  # noqa: E402
    REQUEST_STATUSES,
    classify_requests_verb,
    interpret_requests_exit,
    validate_request_action_payload,
    validate_requests_command,
)


class RequestsSkillValidatorTests(unittest.TestCase):
    def test_verb_classification_covers_read_acting_and_operator_verbs(self):
        self.assertEqual(len(REQUEST_STATUSES), 10)
        for v in ("list", "get", "waiting", "prices", "vote"):
            self.assertEqual(classify_requests_verb(v), "R")
        for v in ("pick", "skip", "self", "vote-open"):
            self.assertEqual(classify_requests_verb(v), "A")
        for v in ("outcome", "sweep", "tell-owed", "reset"):
            self.assertEqual(classify_requests_verb(v), "O")
        with self.assertRaises(ValueError):
            classify_requests_verb("delete")

    def test_validate_requests_command_blocks_operator_verbs_and_bad_flags(self):
        self.assertTrue(validate_requests_command("hands/requests list --status pending --max 25")["ok"])
        self.assertTrue(validate_requests_command("hands/requests get 42")["ok"])
        self.assertTrue(validate_requests_command("hands/requests waiting --days 3")["ok"])
        self.assertEqual(validate_requests_command("hands/requests pick")["kind"], "A")

        self.assertEqual(validate_requests_command("hands/requests outcome")["reason"], "operator_only_verb")
        self.assertEqual(validate_requests_command("hands/requests reset 42")["reason"], "operator_only_verb")
        self.assertEqual(validate_requests_command("hands/requests list --status bogus")["reason"], "invalid_status_filter")
        self.assertEqual(validate_requests_command("hands/requests get 0")["reason"], "invalid_request_id")
        self.assertEqual(validate_requests_command("hands/requests list & whoami")["reason"], "chained_command_forbidden")

    def test_validate_request_action_payload_and_exit_codes(self):
        self.assertTrue(validate_request_action_payload("pick", {"id": 5, "reason": "clear scope"})["ok"])
        self.assertTrue(validate_request_action_payload("self", {"text": "add retry jitter"})["ok"])
        self.assertTrue(validate_request_action_payload("vote-open", {"text": "Vote!", "options": [1, 2, 3]})["ok"])

        dup_vote = validate_request_action_payload("vote-open", {"text": "Vote!", "options": [2, 2]})
        self.assertFalse(dup_vote["ok"])
        self.assertIn("duplicate_vote_options", dup_vote["errors"])

        ref = interpret_requests_exit(2, {"rule": "paid_first", "refused": "a paid request is waiting"})
        self.assertEqual(ref["outcome"], "refused")
        self.assertEqual(ref["rule"], "paid_first")
        self.assertEqual(ref["reason"], "a paid request is waiting")


if __name__ == "__main__":
    unittest.main()
