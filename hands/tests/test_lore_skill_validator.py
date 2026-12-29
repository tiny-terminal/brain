"""Tests for teeny_hands.lore_skillcheck validator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.lore_skillcheck import (  # noqa: E402
    CHRONICLE_CHARS,
    EVENT_KINDS,
    MAX_DAYS,
    MIN_DAYS,
    classify_lore_verb,
    format_generation_story_citation,
    interpret_lore_exit,
    validate_lore_command,
    validate_lore_events_response,
)


class LoreSkillValidatorTests(unittest.TestCase):
    def test_verb_classification_and_citation_helper(self):
        self.assertEqual((MIN_DAYS, MAX_DAYS, CHRONICLE_CHARS), (1, 14, 1500))
        self.assertEqual(EVENT_KINDS, frozenset({"generation", "merged_pr", "bounty_paid"}))
        self.assertEqual(classify_lore_verb("events"), "R")
        self.assertEqual(format_generation_story_citation("gen-42"), "evolve:gen-42")
        with self.assertRaises(ValueError):
            classify_lore_verb("write")
        with self.assertRaises(ValueError):
            format_generation_story_citation("bad id")

    def test_validate_lore_command_enforces_days_bounds_and_shell_safety(self):
        default_cmd = validate_lore_command("hands/lore events")
        self.assertTrue(default_cmd["ok"])
        self.assertEqual(default_cmd["days"], 1)

        window_cmd = validate_lore_command("hands/lore events --days 14")
        self.assertTrue(window_cmd["ok"])
        self.assertEqual(window_cmd["days"], 14)

        self.assertEqual(validate_lore_command("hands/lore events --days 0")["reason"], "invalid_days_window")
        self.assertEqual(validate_lore_command("hands/lore events --days=15")["reason"], "invalid_days_window")
        self.assertEqual(validate_lore_command("DRY_RUN=1 hands/lore events")["reason"], "env_override_forbidden")
        self.assertEqual(validate_lore_command("hands/lore events | cat")["reason"], "chained_command_forbidden")

    def test_validate_lore_events_response_and_exit_codes(self):
        empty = validate_lore_events_response({"events": []})
        self.assertTrue(empty["ok"])
        self.assertTrue(empty["should_skip_episode"])

        populated = validate_lore_events_response(
            {
                "events": [
                    {"kind": "generation", "id": "g-12", "chronicle": "Shipped cleaner scheduler."},
                    {"kind": "bounty_paid"},
                ],
                "unavailable": ["github"],
            }
        )
        self.assertTrue(populated["ok"])
        self.assertFalse(populated["should_skip_episode"])

        bad = validate_lore_events_response(
            {"events": [{"kind": "generation", "id": "", "chronicle": "x" * 1501}], "unavailable": [""]}
        )
        self.assertFalse(bad["ok"])
        self.assertIn("missing_generation_id", bad["errors"])
        self.assertIn("invalid_chronicle_excerpt", bad["errors"])
        self.assertIn("invalid_unavailable_list", bad["errors"])
        self.assertEqual(interpret_lore_exit(0)["outcome"], "ok")


if __name__ == "__main__":
    unittest.main()
