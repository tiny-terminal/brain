"""Tests for teeny_hands.telegram_skillcheck validator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.telegram_skillcheck import (  # noqa: E402
    MAX_INGEST_MAX,
    MAX_TELEGRAM_TEXT_UTF16,
    TELEGRAM_STATUSES,
    classify_telegram_verb,
    interpret_telegram_exit,
    validate_telegram_command,
    validate_telegram_send_payload,
)


class TelegramSkillValidatorTests(unittest.TestCase):
    def test_verb_classification_and_constants(self) -> None:
        self.assertEqual(TELEGRAM_STATUSES, ("offered", "held", "skipped", "seen", "replied"))
        self.assertEqual(MAX_INGEST_MAX, 100)
        self.assertEqual(MAX_TELEGRAM_TEXT_UTF16, 4096)
        self.assertEqual(classify_telegram_verb("whoami"), "R")
        self.assertEqual(classify_telegram_verb("chats"), "R")
        self.assertEqual(classify_telegram_verb("ingest"), "J")
        self.assertEqual(classify_telegram_verb("queue"), "J")
        self.assertEqual(classify_telegram_verb("send"), "A")
        with self.assertRaises(ValueError):
            classify_telegram_verb("broadcast")

    def test_validate_telegram_command_enforces_job_fence_and_flags(self) -> None:
        self.assertTrue(validate_telegram_command("hands/telegram whoami")["ok"])
        self.assertTrue(validate_telegram_command("hands/telegram chats")["ok"])
        send_cmd = validate_telegram_command("hands/telegram \\\n send")
        self.assertTrue(send_cmd["ok"])
        self.assertTrue(send_cmd["takes_body"])

        self.assertEqual(validate_telegram_command("hands/telegram ingest")["reason"], "job_only_verb")
        self.assertEqual(validate_telegram_command("hands/telegram queue")["reason"], "job_only_verb")

        ing = validate_telegram_command("hands/telegram ingest --max 25", caller="job")
        self.assertTrue(ing["ok"])
        self.assertEqual(ing["max"], 25)
        self.assertEqual(
            validate_telegram_command("hands/telegram ingest --max 101", caller="job")["reason"],
            "invalid_max",
        )
        self.assertEqual(
            validate_telegram_command("hands/telegram ingest --max 0 --help", caller="job")["reason"],
            "invalid_max",
        )

        q = validate_telegram_command("hands/telegram queue --status=offered", caller="job")
        self.assertTrue(q["ok"])
        self.assertEqual(q["status"], "offered")
        self.assertEqual(
            validate_telegram_command("hands/telegram queue --status pending", caller="job")["reason"],
            "invalid_status",
        )

        self.assertEqual(validate_telegram_command("hands/telegram 'whoami '")["reason"], "unknown_verb")
        self.assertEqual(validate_telegram_command("hands/telegram send --text hi")["reason"], "body_must_use_stdin")
        self.assertEqual(validate_telegram_command("DRY_RUN=0 hands/telegram send")["reason"], "env_override_forbidden")
        self.assertEqual(
            validate_telegram_command("hands/telegram whoami # --help")["reason"],
            "unsupported_shell_syntax",
        )
        self.assertEqual(
            validate_telegram_command("hands/telegram send --bot-token=abc")["reason"],
            "secret_argument_forbidden",
        )

    def test_send_payload_validator_and_exit_interpreter(self) -> None:
        self.assertTrue(
            validate_telegram_send_payload({"chat_id": -100123456, "text": "hello there", "reply_to": 42})["ok"]
        )
        self.assertTrue(validate_telegram_send_payload({"chat_id": "-100123", "text": "gm", "reply_to": ""})["ok"])

        bad = validate_telegram_send_payload(
            {"chat_id": True, "text": "   ", "reply_to": "abc", "extra": 1}
        )
        self.assertFalse(bad["ok"])
        self.assertEqual(
            set(bad["errors"]),
            {"unknown_fields", "invalid_chat_id", "invalid_reply_to", "invalid_text"},
        )

        too_long = validate_telegram_send_payload({"chat_id": 1, "text": "a" * 4097})
        self.assertIn("text_too_long", too_long["errors"])

        refused = interpret_telegram_exit(2, {"rule": "unknown_chat", "refused": "never cold"})
        self.assertEqual(refused["outcome"], "refused")
        self.assertEqual(refused["rule"], "unknown_chat")
        self.assertEqual(refused["reason"], "never cold")
        self.assertFalse(refused["retry_unchanged"])


if __name__ == "__main__":
    unittest.main()
