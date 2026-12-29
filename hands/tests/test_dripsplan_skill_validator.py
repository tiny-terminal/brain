"""Tests for teeny_hands.dripsplan_skillcheck invocation and exit validator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.dripsplan_skillcheck import (  # noqa: E402
    classify_dripsplan_invocation,
    interpret_dripsplan_exit,
    validate_dripsplan_command,
)


class DripsplanSkillValidatorTests(unittest.TestCase):
    def test_undocumented_verbs_default_to_acting_unless_help(self):
        self.assertEqual(classify_dripsplan_invocation("validate"), "A")
        self.assertEqual(classify_dripsplan_invocation("plan", ["--json"]), "A")
        self.assertEqual(classify_dripsplan_invocation("plan", ["--help"]), "R")
        self.assertEqual(classify_dripsplan_invocation("--help"), "R")
        with self.assertRaises(ValueError):
            classify_dripsplan_invocation("   ")

    def test_validate_dripsplan_command_checks_quotes_substitutions_and_blank_verbs(self):
        ok = validate_dripsplan_command("hands/dripsplan plan --help")
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["kind"], "R")

        quoted_semi = validate_dripsplan_command("hands/dripsplan validate 'config;v1.json'")
        self.assertTrue(quoted_semi["ok"])
        self.assertEqual(quoted_semi["flags"], ["config;v1.json"])

        quoted_pipe = validate_dripsplan_command('hands/dripsplan validate "a|b.json"')
        self.assertTrue(quoted_pipe["ok"])
        self.assertEqual(quoted_pipe["flags"], ["a|b.json"])

        self.assertEqual(
            validate_dripsplan_command("DRY_RUN=0 hands/dripsplan plan")["reason"],
            "env_override_forbidden",
        )
        self.assertEqual(
            validate_dripsplan_command("hands/dripsplan plan && echo done")["reason"],
            "chained_command_forbidden",
        )
        self.assertEqual(
            validate_dripsplan_command("hands/dripsplan --help & touch background")["reason"],
            "chained_command_forbidden",
        )
        self.assertEqual(
            validate_dripsplan_command("hands/dripsplan --help $(touch injected)")["reason"],
            "unsupported_shell_syntax",
        )
        self.assertEqual(
            validate_dripsplan_command('hands/dripsplan --help "$(touch injected)"')["reason"],
            "unsupported_shell_syntax",
        )
        self.assertEqual(
            validate_dripsplan_command("hands/dripsplan ''")["reason"],
            "missing_verb",
        )
        self.assertEqual(
            validate_dripsplan_command("hands/dripsplan '   '")["reason"],
            "missing_verb",
        )
        self.assertEqual(
            validate_dripsplan_command("hands/dripsplan plan --private-key=abc")["reason"],
            "secret_argument_forbidden",
        )
        self.assertEqual(
            validate_dripsplan_command("./hands/dripsplan plan")["reason"],
            "must_run_from_repo_root",
        )

    def test_interpret_dripsplan_exit_handles_refusal_and_bool_rejection(self):
        self.assertEqual(interpret_dripsplan_exit(0)["status"], "success")
        ref = interpret_dripsplan_exit(2, {"rule": "split_total", "refused": "weights exceed 100%"})
        self.assertEqual(ref["status"], "refused")
        self.assertFalse(ref["retry_unchanged"])
        self.assertEqual(ref["rule"], "split_total")
        self.assertEqual(ref["reason"], "weights exceed 100%")
        self.assertEqual(interpret_dripsplan_exit(3)["status"], "error")
        with self.assertRaises(TypeError):
            interpret_dripsplan_exit(False)


if __name__ == "__main__":
    unittest.main()
