"""Tests for teeny_hands.ladder_skillcheck validator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.ladder_skillcheck import (  # noqa: E402
    DEFAULT_REPO,
    LABEL,
    PROPOSAL_DAYS,
    PROPOSAL_FIELD_LIMITS,
    classify_ladder_verb,
    interpret_ladder_exit,
    validate_ladder_command,
    validate_propose_payload,
)


class LadderSkillValidatorTests(unittest.TestCase):
    def test_verb_classification_and_metadata(self):
        self.assertEqual(LABEL, "fence-proposal")
        self.assertEqual(PROPOSAL_DAYS, 7)
        self.assertEqual(DEFAULT_REPO, "tiny-terminal/brain")
        self.assertEqual(PROPOSAL_FIELD_LIMITS["evidence"], 3000)
        self.assertEqual(classify_ladder_verb("report"), "R")
        self.assertEqual(classify_ladder_verb("fences"), "R")
        self.assertEqual(classify_ladder_verb("propose"), "A")
        with self.assertRaises(ValueError):
            classify_ladder_verb("unlock")

    def test_validate_ladder_command_guards_shell_syntax_and_flags(self):
        self.assertTrue(validate_ladder_command("hands/ladder report")["ok"])
        self.assertEqual(validate_ladder_command("hands/ladder propose")["kind"], "A")
        self.assertEqual(validate_ladder_command("hands/ladder propose --help")["kind"], "R")
        self.assertEqual(validate_ladder_command("hands/ladder report --extra")["reason"], "unexpected_argument")
        self.assertEqual(validate_ladder_command("DRY_RUN=0 hands/ladder propose")["reason"], "env_override_forbidden")
        self.assertEqual(validate_ladder_command("hands/ladder report; whoami")["reason"], "chained_command_forbidden")

    def test_validate_propose_payload_enforces_exact_fields_caps_and_slugs(self):
        valid = {
            "fence": "ladder:spend",
            "title": "Raise daily research search cap",
            "ask": "Allow two extra paid web queries per day.",
            "evidence": "30 clean days with zero hold or cap events.",
            "would_do": "Run primary-source checks on arXiv preprints.",
            "risk": "Bounded by $2/day wallet policy ceiling.",
        }
        self.assertTrue(validate_propose_payload(valid, known_capabilities={"spend"})["ok"])

        bad = validate_propose_payload(
            {
                **valid,
                "fence": "ladder:unknown",
                "title": "T" * 121,
                "risk": "   ",
                "extra": "nope",
            },
            known_capabilities={"spend"},
        )
        self.assertFalse(bad["ok"])
        for err in ("unknown_fields", "over_limit_title", "missing_risk", "unknown_ladder_capability"):
            self.assertIn(err, bad["errors"])

        ref = interpret_ladder_exit(2, {"rule": "shape", "refused": "a proposal needs risk"})
        self.assertEqual(ref["outcome"], "refused")
        self.assertEqual(ref["reason"], "a proposal needs risk")


if __name__ == "__main__":
    unittest.main()
