"""Tests for teeny_hands.call_skillcheck validator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.call_skillcheck import (  # noqa: E402
    CALL_FIELDS,
    CALL_METHODS,
    MAX_ANSWER,
    MAX_BODY,
    MAX_PAIRS,
    MAX_PATH,
    MAX_STRING,
    MAX_VALUE,
    classify_call_verb,
    interpret_call_exit,
    is_valid_service_name,
    validate_call_command,
    validate_call_send_payload,
)


class CallSkillValidatorTests(unittest.TestCase):
    def test_verb_classification_and_constants(self) -> None:
        self.assertEqual(CALL_FIELDS, ("service", "method", "path", "query", "body"))
        self.assertEqual(CALL_METHODS, ("GET", "POST", "PUT", "PATCH", "DELETE"))
        self.assertEqual((MAX_PATH, MAX_PAIRS, MAX_VALUE, MAX_BODY, MAX_STRING), (300, 30, 500, 32768, 20000))
        self.assertEqual(MAX_ANSWER, 262144)
        self.assertEqual(classify_call_verb("send"), "A")
        with self.assertRaises(ValueError):
            classify_call_verb("list")

        self.assertTrue(is_valid_service_name("devto-api"))
        self.assertFalse(is_valid_service_name("DevTo"))
        self.assertFalse(is_valid_service_name("-bad"))

    def test_validate_call_command_enforces_stdin_and_shell_fences(self) -> None:
        res = validate_call_command("hands/call send")
        self.assertTrue(res["ok"])
        self.assertEqual(res["kind"], "A")
        self.assertTrue(res["takes_body"])

        hlp = validate_call_command("hands/call send --help")
        self.assertTrue(hlp["ok"])
        self.assertEqual(hlp["kind"], "R")
        self.assertFalse(hlp["takes_body"])

        self.assertEqual(validate_call_command("hands/call")["reason"], "missing_verb")
        self.assertEqual(validate_call_command("hands/call send --service x")["reason"], "body_must_use_stdin")
        self.assertEqual(validate_call_command("hands/call send --token=abc")["reason"], "secret_argument_forbidden")
        self.assertEqual(validate_call_command("DRY_RUN=0 hands/call send")["reason"], "env_override_forbidden")
        self.assertEqual(validate_call_command("hands/call send; echo ok")["reason"], "chained_command_forbidden")

    def test_validate_call_send_payload_matches_request_parse_contracts(self) -> None:
        read_res = validate_call_send_payload(
            {"service": "blog", "method": "GET", "path": "/v1/articles", "query": {"page": 1, "published": True}}
        )
        self.assertTrue(read_res["ok"])
        self.assertTrue(read_res["is_read"])

        write_res = validate_call_send_payload(
            {
                "service": "blog",
                "method": "POST",
                "path": "/v1/articles",
                "body": {"title": "Hello", "tags": ["ai", "python"]},
            }
        )
        self.assertTrue(write_res["ok"])
        self.assertFalse(write_res["is_read"])

        # GET forbids body even when body is None (`"body" in raw` in call/request.py)
        get_with_body = validate_call_send_payload(
            {"service": "blog", "method": "GET", "path": "/v1/articles", "body": None}
        )
        self.assertIn("get_forbids_body", get_with_body["errors"])

        for bad_path in ("v1/x", "/v1/../x", "/v1//x", "/v1/.", "/v1/x?a=1", "/v1/x%20y", "/v1/a b"):
            self.assertIn(
                "invalid_path",
                validate_call_send_payload({"service": "blog", "method": "GET", "path": bad_path})["errors"],
                bad_path,
            )

        bad_key = validate_call_send_payload(
            {"service": "blog", "method": "POST", "path": "/v1/x", "body": {"not a field name!": "hi"}}
        )
        self.assertIn("invalid_body", bad_key["errors"])

        bad_surrogate = validate_call_send_payload(
            {"service": "blog", "method": "POST", "path": "/v1/x", "body": {"text": "\ud800"}}
        )
        self.assertIn("invalid_unicode", bad_surrogate["errors"])

        too_long = validate_call_send_payload(
            {"service": "blog", "method": "POST", "path": "/v1/x", "body": {"text": "a" * (MAX_STRING + 1)}}
        )
        self.assertIn("body_string_too_long", too_long["errors"])

    def test_exit_interpreter(self) -> None:
        dry = interpret_call_exit(0, {"dry_run": True, "would": {"service": "blog"}})
        self.assertEqual(dry["outcome"], "dry_run")

        refused = interpret_call_exit(2, {"rule": "allow", "refused": "POST /admin is not allowed"})
        self.assertEqual(refused["outcome"], "refused")
        self.assertEqual(refused["rule"], "allow")


if __name__ == "__main__":
    unittest.main()
