"""Tests for teeny_hands.babysit_skillcheck validator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.babysit_skillcheck import (  # noqa: E402
    MAX_AUDIT_PR_NUMBER,
    MAX_AUDITS_LIMIT,
    MAX_INJECTION_DAYS,
    MAX_INJECTIONS_LIMIT,
    MAX_QUEUE_LIMIT,
    classify_babysit_verb,
    interpret_babysit_exit,
    validate_babysit_command,
    validate_babysit_payload,
)


class BabysitSkillValidatorTests(unittest.TestCase):
    def test_verb_classification_and_constants(self):
        self.assertEqual(MAX_QUEUE_LIMIT, 100)
        self.assertEqual(MAX_AUDITS_LIMIT, 200)
        self.assertEqual(MAX_INJECTIONS_LIMIT, 500)
        self.assertEqual(MAX_INJECTION_DAYS, 365)
        self.assertEqual(MAX_AUDIT_PR_NUMBER, 1_000_000_000)
        self.assertEqual(classify_babysit_verb("queue"), "R")
        self.assertEqual(classify_babysit_verb("audit"), "R")
        self.assertEqual(classify_babysit_verb("triage"), "A")
        self.assertEqual(classify_babysit_verb("merge"), "A")
        self.assertEqual(classify_babysit_verb("sweep"), "J")
        with self.assertRaises(ValueError):
            classify_babysit_verb("approve")

    def test_validate_babysit_command_enforces_job_fence_limits_and_shell_rules(self):
        self.assertTrue(validate_babysit_command("hands/babysit queue --repo tiny-terminal/brain --max 100")["ok"])
        self.assertTrue(validate_babysit_command("hands/babysit audits --max 101")["ok"])
        self.assertTrue(validate_babysit_command("hands/babysit audits --max 200")["ok"])
        self.assertTrue(validate_babysit_command("hands/babysit injections --days 7 --max 500")["ok"])
        self.assertTrue(validate_babysit_command("hands/babysit audit tiny-terminal/brain 10000001")["ok"])
        self.assertTrue(validate_babysit_command("hands/babysit audit tiny-terminal/brain 1000000000")["ok"])
        self.assertEqual(validate_babysit_command("hands/babysit merge")["kind"], "A")

        # Line continuations: unquoted, double-quoted, single-quoted
        self.assertTrue(validate_babysit_command("hands/babysit audit tiny-terminal/brain 4\\\n2")["ok"])
        self.assertTrue(validate_babysit_command("hands/babysit queue \\\n --max 20")["ok"])
        self.assertTrue(validate_babysit_command('hands/babysit audit tiny-terminal/brain "4\\\n2"')["ok"])
        self.assertEqual(
            validate_babysit_command("hands/babysit audit tiny-terminal/brain '4\\\n2'")["reason"],
            "invalid_pr_number",
        )

        # Unquoted shell comments rejected vs quoted literal '#' preserved as argument
        self.assertEqual(validate_babysit_command("hands/babysit merge # --help")["reason"], "unsupported_shell_syntax")
        self.assertEqual(validate_babysit_command("hands/babysit triage # --help")["reason"], "unsupported_shell_syntax")
        self.assertEqual(
            validate_babysit_command("hands/babysit queue --repo 'tiny/#not-comment'")["reason"],
            "invalid_repo_slug",
        )

        # Repo syntax matching split_repo & per-verb limits
        for bad_repo in ("invalid_slug", "./brain", "tiny-terminal/..", "tiny-terminal/brain.git", " tiny-terminal/brain "):
            self.assertEqual(
                validate_babysit_command(f"hands/babysit queue --repo={bad_repo!r}")["reason"],
                "invalid_repo_slug",
            )
        self.assertEqual(validate_babysit_command("hands/babysit queue --max 101")["reason"], "invalid_max_limit")
        self.assertEqual(validate_babysit_command("hands/babysit audits --max 201")["reason"], "invalid_max_limit")
        self.assertEqual(validate_babysit_command("hands/babysit injections --max 501")["reason"], "invalid_max_limit")
        self.assertEqual(
            validate_babysit_command("hands/babysit audit tiny-terminal/brain 1000000001")["reason"],
            "invalid_pr_number",
        )
        self.assertEqual(validate_babysit_command("hands/babysit sweep --max 10")["reason"], "job_only_verb")
        self.assertEqual(validate_babysit_command("hands/babysit audit tiny-terminal/brain 0")["reason"], "invalid_pr_number")
        self.assertEqual(validate_babysit_command("BABYSIT_MERGE=1 hands/babysit merge")["reason"], "env_override_forbidden")
        self.assertEqual(validate_babysit_command("hands/babysit queue; echo hi")["reason"], "chained_command_forbidden")
        self.assertEqual(validate_babysit_command("hands/babysit $(whoami)")["reason"], "unsupported_shell_syntax")

    def test_validate_payloads_and_exit_interpreter(self):
        sha = "a" * 40
        self.assertTrue(validate_babysit_payload("triage", {"repo": "tiny-terminal/brain", "number": 10_000_001})["ok"])
        self.assertTrue(
            validate_babysit_payload("merge", {"repo": "tiny-terminal/brain", "number": 10**12, "head_sha": sha})["ok"]
        )

        for bad_repo in ("./brain", "tiny-terminal/..", " tiny-terminal/brain ", "tiny-terminal/brain.git"):
            res = validate_babysit_payload("triage", {"repo": bad_repo, "number": 42})
            self.assertIn("invalid_repo", res["errors"])

        newline_sha = validate_babysit_payload(
            "merge", {"repo": "tiny-terminal/brain", "number": 42, "head_sha": sha + "\n"}
        )
        self.assertFalse(newline_sha["ok"])
        self.assertIn("invalid_head_sha", newline_sha["errors"])

        bad = validate_babysit_payload("merge", {"repo": "bad", "number": True, "head_sha": "abcd", "extra": 1})
        self.assertFalse(bad["ok"])
        for err in ("unknown_fields", "invalid_repo", "invalid_number", "invalid_head_sha"):
            self.assertIn(err, bad["errors"])

        refused = interpret_babysit_exit(2, {"rule": "stale_head", "refused": "head_sha moved"})
        self.assertEqual(refused["outcome"], "refused")
        self.assertEqual(refused["reason"], "head_sha moved")
        with self.assertRaises(TypeError):
            interpret_babysit_exit(False)


if __name__ == "__main__":
    unittest.main()
