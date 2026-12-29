"""Tests for teeny_hands.keychain_skillcheck validator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.keychain_skillcheck import (  # noqa: E402
    FILL_FLAG,
    PASSWORD_LENGTH,
    classify_keychain_verb,
    interpret_keychain_exit,
    normalize_keychain_handle,
    normalize_keychain_site,
    validate_keychain_command,
)


class KeychainSkillValidatorTests(unittest.TestCase):
    def test_verb_classification_and_normalizers(self) -> None:
        self.assertEqual(PASSWORD_LENGTH, 24)
        self.assertEqual(FILL_FLAG, "TEENY_KEYCHAIN_FILL")
        self.assertEqual(classify_keychain_verb("create"), "A")
        self.assertEqual(classify_keychain_verb("list"), "R")
        self.assertEqual(classify_keychain_verb("secret"), "J")
        self.assertEqual(classify_keychain_verb("reveal"), "O")
        with self.assertRaises(ValueError):
            classify_keychain_verb("reset")

        self.assertEqual(normalize_keychain_site("WWW.Example.com."), "example.com")
        self.assertIsNone(normalize_keychain_site("https://example.com"))
        self.assertEqual(normalize_keychain_handle("teeny_bot@example.com"), "teeny_bot@example.com")
        self.assertIsNone(normalize_keychain_handle("bad handle"))

    def test_validate_keychain_command_enforces_exec_and_role_fences(self) -> None:
        self.assertEqual(validate_keychain_command("hands/keychain list")["reason"], "exec_denied_hand")

        self.assertTrue(validate_keychain_command("hands/keychain list", caller="playbook")["ok"])
        self.assertEqual(
            validate_keychain_command("hands/keychain create --site example.com --handle teeny", caller="playbook")[
                "reason"
            ],
            "playbook_list_only",
        )
        self.assertEqual(
            validate_keychain_command("hands/keychain reveal --site example.com", caller="job")["reason"],
            "operator_only_verb",
        )

        created = validate_keychain_command(
            "hands/keychain create --site www.example.org --handle teeny --why signup",
            caller="operator",
        )
        self.assertTrue(created["ok"])
        self.assertEqual(created["site"], "example.org")
        self.assertEqual(created["handle"], "teeny")

        sec = validate_keychain_command(
            "hands/keychain secret --host accounts.example.org --handle teeny",
            caller="job",
        )
        self.assertTrue(sec["ok"])
        self.assertEqual(sec["host"], "accounts.example.org")

        rev = validate_keychain_command("hands/keychain reveal --site example.org", caller="operator")
        self.assertTrue(rev["ok"])
        self.assertEqual(rev["site"], "example.org")

        self.assertEqual(
            validate_keychain_command("hands/keychain create --site bad_domain --handle teeny", caller="operator")[
                "reason"
            ],
            "invalid_site",
        )
        self.assertEqual(
            validate_keychain_command("hands/keychain create --site example.org", caller="operator")["reason"],
            "missing_handle",
        )
        self.assertEqual(
            validate_keychain_command("hands/keychain secret", caller="job")["reason"],
            "missing_host",
        )
        self.assertEqual(
            validate_keychain_command("TEENY_KEYCHAIN_FILL=1 hands/keychain secret --host example.org", caller="job")[
                "reason"
            ],
            "env_override_forbidden",
        )

    def test_exit_interpreter(self) -> None:
        refused = interpret_keychain_exit(2, {"rule": "exists", "refused": "already has a password"})
        self.assertEqual(refused["outcome"], "refused")
        self.assertEqual(refused["rule"], "exists")
        self.assertEqual(refused["reason"], "already has a password")


if __name__ == "__main__":
    unittest.main()
