"""Tests for teeny_hands.lab_skillcheck validator."""

from __future__ import annotations

from datetime import datetime, timezone
import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.lab_skillcheck import (  # noqa: E402
    LAB_STATUSES,
    LAB_SURFACES,
    LAB_VERDICTS,
    MAX_DAYS,
    MAX_HYPOTHESIS_CHARS,
    MAX_LESSON_CHARS,
    MAX_LESSONS_LIMIT,
    MAX_POSTS,
    classify_lab_verb,
    interpret_lab_exit,
    validate_conclude_payload,
    validate_lab_command,
    validate_propose_payload,
)


class LabSkillValidatorTests(unittest.TestCase):
    def test_verb_classification_and_constants(self):
        self.assertEqual(MAX_HYPOTHESIS_CHARS, 300)
        self.assertEqual(MAX_LESSON_CHARS, 200)
        self.assertEqual(MAX_LESSONS_LIMIT, 20)
        self.assertEqual(MAX_POSTS, 20)
        self.assertEqual(MAX_DAYS, 30)
        self.assertEqual(LAB_SURFACES, ("x", "moltbook"))
        self.assertEqual(LAB_STATUSES, ("open", "concluded", "all"))
        self.assertEqual(LAB_VERDICTS, ("works", "fails", "unclear"))
        self.assertEqual(classify_lab_verb("propose"), "A")
        self.assertEqual(classify_lab_verb("score"), "J")
        self.assertEqual(classify_lab_verb("conclude"), "A")
        self.assertEqual(classify_lab_verb("list"), "R")
        self.assertEqual(classify_lab_verb("lessons"), "R")

    def test_validate_lab_command_blocks_score_comments_and_bounds_flags(self):
        self.assertTrue(validate_lab_command("hands/lab list --status open --limit 10")["ok"])
        self.assertTrue(validate_lab_command("hands/lab list --limit=0000001")["ok"])
        self.assertTrue(validate_lab_command("hands/lab lessons --max=0000001")["ok"])
        self.assertTrue(validate_lab_command("hands/lab lessons --max 20")["ok"])
        self.assertTrue(validate_lab_command("hands/lab propose --source mind")["ok"])
        self.assertTrue(validate_lab_command("hands/lab propose --source=--foo")["ok"])

        self.assertEqual(validate_lab_command("hands/lab score --id 3")["reason"], "job_only_verb")
        self.assertEqual(validate_lab_command("hands/lab --help # '\nhands/lab score\n# '")["reason"], "unsupported_shell_syntax")
        self.assertEqual(validate_lab_command("hands/lab lessons --max 21 --help")["reason"], "invalid_max_lessons")
        self.assertEqual(validate_lab_command("hands/lab propose --source --help")["reason"], "invalid_source")
        self.assertEqual(validate_lab_command("hands/lab propose --source --foo")["reason"], "invalid_source")
        self.assertEqual(validate_lab_command("hands/lab lessons --max 21")["reason"], "invalid_max_lessons")
        self.assertEqual(validate_lab_command("hands/lab list --status pending")["reason"], "invalid_status")

    def test_propose_conclude_payloads_and_exit_interpreter(self):
        fixed_now = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc).timestamp()
        good_prop = validate_propose_payload(
            {"surface": "x", "hypothesis": "questions double replies", "format": "question", "metric": "views", "posts": 20, "deadline_days": 30},
            now=fixed_now,
        )
        self.assertTrue(good_prop["ok"])
        self.assertTrue(
            validate_propose_payload(
                {"surface": "moltbook", "hypothesis": "short post", "format": "note", "posts": 3, "deadline": "2026-12-31"},
                now=fixed_now,
            )["ok"]
        )
        self.assertFalse(
            validate_propose_payload(
                {"surface": "moltbook", "hypothesis": "short post", "format": "note", "metric": "views", "posts": 3, "deadline_days": 7},
                now=fixed_now,
            )["ok"]
        )
        self.assertFalse(
            validate_propose_payload(
                {"surface": "x", "hypothesis": "h" * 301, "format": "note", "posts": 21, "deadline_days": 31},
                now=fixed_now,
            )["ok"]
        )
        self.assertFalse(
            validate_propose_payload(
                {"surface": "x", "hypothesis": "short", "format": "note", "posts": 3, "deadline": "2000-01-01"},
                now=fixed_now,
            )["ok"]
        )
        bad_prop = validate_propose_payload(
            {"surface": "reddit", "hypothesis": "", "format": "note", "posts": True, "deadline_days": 7, "deadline": "2026-12-31"},
            now=fixed_now,
        )
        self.assertFalse(bad_prop["ok"])
        for err in ("invalid_surface", "missing_hypothesis", "invalid_posts", "ambiguous_or_missing_deadline"):
            self.assertIn(err, bad_prop["errors"])

        self.assertTrue(validate_conclude_payload({"id": 10**9, "verdict": "works", "lesson": "Short questions lifted replies."})["ok"])
        self.assertFalse(validate_conclude_payload({"id": 10**9 + 1, "verdict": "unclear", "lesson": "Short lesson."})["ok"])
        self.assertFalse(validate_conclude_payload({"id": 4, "verdict": "works", "lesson": "two\nlines"})["ok"])
        self.assertEqual(interpret_lab_exit(2, {"refused": "experiment not due yet"})["reason"], "experiment not due yet")


if __name__ == "__main__":
    unittest.main()
