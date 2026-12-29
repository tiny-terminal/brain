"""Tests for teeny_hands.people_skillcheck validator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.people_skillcheck import (  # noqa: E402
    MAX_PROMISE_DAYS,
    PEOPLE_SURFACES,
    PROMISE_STATUSES,
    REGULAR_DAYS,
    WHAT_CHARS,
    classify_people_verb,
    interpret_people_exit,
    normalize_person_key,
    validate_people_close_payload,
    validate_people_command,
    validate_people_promise_payload,
)


class PeopleSkillValidatorTests(unittest.TestCase):
    def test_verb_classification_and_handle_normalization(self) -> None:
        self.assertEqual(PEOPLE_SURFACES, ("x", "moltbook", "reddit", "mail", "telegram", "gh"))
        self.assertEqual(PROMISE_STATUSES, ("open", "kept", "dropped"))
        self.assertEqual((REGULAR_DAYS, WHAT_CHARS, MAX_PROMISE_DAYS), (2, 300, 90))
        for r_verb in ("list", "get"):
            self.assertEqual(classify_people_verb(r_verb), "R")
        for a_verb in ("promise", "kept", "drop"):
            self.assertEqual(classify_people_verb(a_verb), "A")
        self.assertEqual(classify_people_verb("forget"), "O")

        self.assertEqual(normalize_person_key("  @Alice_Dev "), "alice_dev")
        self.assertEqual(normalize_person_key("Alice <Alice.Dev@Example.COM>"), "alice.dev@example.com")
        self.assertIsNone(normalize_person_key("@@@"))
        self.assertIsNone(normalize_person_key("a" * 201))

    def test_validate_people_command_enforces_operator_fence_and_args(self) -> None:
        lst = validate_people_command("hands/people list --all")
        self.assertTrue(lst["ok"])
        self.assertFalse(lst["regulars_only"])

        got = validate_people_command("hands/people get x @Bob")
        self.assertTrue(got["ok"])
        self.assertEqual((got["surface"], got["who"]), ("x", "bob"))

        prom = validate_people_command("hands/people promise")
        self.assertTrue(prom["ok"])
        self.assertTrue(prom["takes_body"])

        self.assertEqual(
            validate_people_command("hands/people forget x @Bob")["reason"],
            "operator_only_verb",
        )
        op_forget = validate_people_command("hands/people forget mail 'Bob <bob@example.com>'", caller="operator")
        self.assertTrue(op_forget["ok"])
        self.assertEqual(op_forget["who"], "bob@example.com")

        self.assertEqual(validate_people_command("hands/people get hn bob")["reason"], "invalid_surface")
        self.assertEqual(validate_people_command("hands/people get x '@@@'")["reason"], "invalid_who")
        self.assertEqual(validate_people_command("hands/people kept 4")["reason"], "body_must_use_stdin")

    def test_payload_validators_and_exit_interpreter(self) -> None:
        self.assertTrue(
            validate_people_promise_payload(
                {"surface": "x", "who": "@ana", "what": "ship the CLI patch", "due_in_hours": 48, "ref": "199"}
            )["ok"]
        )
        self.assertTrue(
            validate_people_promise_payload(
                {"surface": "gh", "who": "ana", "what": "review PR", "due_at": 1_700_003_600},
                now=1_700_000_000,
            )["ok"]
        )
        bad_prom = validate_people_promise_payload(
            {"surface": "hn", "who": "@@", "what": " ", "due_in_hours": 90 * 24 + 1}
        )
        self.assertEqual(
            set(bad_prom["errors"]),
            {"invalid_surface", "invalid_who", "invalid_what", "invalid_due"},
        )

        self.assertTrue(validate_people_close_payload({"id": 7, "note": "merged in #42"})["ok"])
        self.assertIn("invalid_id", validate_people_close_payload({"id": True})["errors"])

        refused = interpret_people_exit(2, {"rule": "stranger", "refused": "never wrote to you"})
        self.assertEqual(refused["outcome"], "refused")
        self.assertEqual(refused["rule"], "stranger")


if __name__ == "__main__":
    unittest.main()
