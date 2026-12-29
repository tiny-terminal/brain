"""Tests for teeny_hands.brief_skillcheck validator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.brief_skillcheck import (  # noqa: E402
    BRIEF_STATUSES,
    LEAD_HOURS,
    LEAD_SURFACES,
    MAX_LEADS,
    MAX_TEXT,
    SURFACES,
    classify_brief_verb,
    interpret_brief_exit,
    validate_brief_command,
    validate_post_payload,
)


class BriefSkillValidatorTests(unittest.TestCase):
    def test_verb_classification_and_constants(self):
        self.assertEqual(MAX_TEXT, 2000)
        self.assertEqual(LEAD_HOURS, 48)
        self.assertEqual(MAX_LEADS, 10)
        self.assertEqual(SURFACES, ("x", "moltbook", "reddit"))
        self.assertEqual(LEAD_SURFACES, ("moltbook", "reddit"))
        self.assertIn("cancelled", BRIEF_STATUSES)
        self.assertEqual(classify_brief_verb("add"), "O")
        self.assertEqual(classify_brief_verb("cancel"), "O")
        self.assertEqual(classify_brief_verb("next"), "R")
        self.assertEqual(classify_brief_verb("leads"), "R")
        self.assertEqual(classify_brief_verb("list"), "R")
        self.assertEqual(classify_brief_verb("post"), "A")
        with self.assertRaises(ValueError):
            classify_brief_verb("delete")

    def test_validate_brief_command_enforces_operator_fence_and_flags(self):
        self.assertTrue(validate_brief_command("hands/brief next")["ok"])
        self.assertTrue(validate_brief_command("hands/brief leads --surface reddit")["ok"])
        self.assertTrue(validate_brief_command("hands/brief list --max 20")["ok"])
        self.assertEqual(validate_brief_command("hands/brief post")["kind"], "A")

        self.assertEqual(validate_brief_command("hands/brief add 'new topic'")["reason"], "operator_only_verb")
        self.assertEqual(validate_brief_command("hands/brief cancel 4")["reason"], "operator_only_verb")
        self.assertEqual(validate_brief_command("hands/brief leads --surface x")["reason"], "invalid_lead_surface")
        self.assertEqual(validate_brief_command("hands/brief list --max 101")["reason"], "invalid_max_limit")
        self.assertEqual(validate_brief_command("DRY_RUN=0 hands/brief post")["reason"], "env_override_forbidden")
        self.assertEqual(validate_brief_command("hands/brief next && echo ok")["reason"], "chained_command_forbidden")
        self.assertEqual(validate_brief_command("hands/brief $(id)")["reason"], "unsupported_shell_syntax")

    def test_validate_post_payload_and_exit_interpreter(self):
        self.assertTrue(validate_post_payload({"id": 7, "text": "Shipping today", "media_ids": ["m1"]})["ok"])
        bad = validate_post_payload({"id": True, "text": "  ", "media_ids": [""], "extra": 1})
        self.assertFalse(bad["ok"])
        for err in ("unknown_fields", "invalid_id", "missing_text", "invalid_media_ids"):
            self.assertIn(err, bad["errors"])

        ok_dry = interpret_brief_exit(0, {"brief": 7, "marked": False})
        self.assertEqual(ok_dry["outcome"], "ok")
        self.assertFalse(ok_dry["marked"])

        refused = interpret_brief_exit(2, {"rule": "pacing", "refused": "hands/x refused the post"})
        self.assertEqual(refused["outcome"], "refused")
        self.assertEqual(refused["reason"], "hands/x refused the post")
        with self.assertRaises(TypeError):
            interpret_brief_exit(True)


if __name__ == "__main__":
    unittest.main()
