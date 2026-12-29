"""Tests for teeny_hands.film_skillcheck validator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.film_skillcheck import (  # noqa: E402
    FILM_STATUSES,
    FILM_STEPS,
    MAX_FILM_BEATS,
    MIN_FILM_BEATS,
    classify_film_verb,
    interpret_film_exit,
    validate_film_command,
    validate_film_make_payload,
)


class FilmSkillValidatorTests(unittest.TestCase):
    def test_verb_classification_and_pipeline_steps(self) -> None:
        self.assertEqual(FILM_STEPS, ("narration", "score", "effects", "plates", "clips", "cut"))
        self.assertTrue({"claimed", "narration", "cut", "done", "failed"}.issubset(FILM_STATUSES))
        self.assertEqual(classify_film_verb("due"), "R")
        self.assertEqual(classify_film_verb("status"), "R")
        self.assertEqual(classify_film_verb("make"), "A")
        self.assertEqual(classify_film_verb("run"), "A")
        with self.assertRaises(ValueError):
            classify_film_verb("render")

    def test_validate_film_command_enforces_shell_and_cli_contract(self) -> None:
        due = validate_film_command("hands/film due")
        self.assertTrue(due["ok"])
        self.assertEqual(due["kind"], "R")
        self.assertFalse(due["takes_body"])

        make = validate_film_command("hands/film make")
        self.assertTrue(make["ok"])
        self.assertEqual(make["kind"], "A")
        self.assertTrue(make["takes_body"])

        st = validate_film_command("hands/film status \
 42")
        self.assertTrue(st["ok"])
        self.assertEqual(st["film_id"], 42)
        self.assertEqual(st["kind"], "R")

        run_cmd = validate_film_command("hands/film run 123")
        self.assertTrue(run_cmd["ok"])
        self.assertEqual(run_cmd["film_id"], 123)
        self.assertEqual(run_cmd["kind"], "A")

        self.assertEqual(validate_film_command("DRY_RUN=0 hands/film make")["reason"], "env_override_forbidden")
        self.assertEqual(validate_film_command("./hands/film due")["reason"], "must_run_from_repo_root")
        self.assertEqual(validate_film_command("hands/film due --extra")["reason"], "unexpected_argument")
        self.assertEqual(validate_film_command("hands/film status 0")["reason"], "invalid_film_id")
        self.assertEqual(validate_film_command("hands/film run abc")["reason"], "invalid_film_id")
        self.assertEqual(validate_film_command("hands/film make --api-key=secret")["reason"], "secret_argument_forbidden")
        self.assertEqual(validate_film_command("hands/film due | cat")["reason"], "chained_command_forbidden")

    def test_make_payload_and_exit_interpreter(self) -> None:
        self.assertEqual((MIN_FILM_BEATS, MAX_FILM_BEATS), (3, 8))
        three_beats = [{"id": "b1"}, {"id": "b2"}, {"id": "b3"}]
        good = validate_film_make_payload({"film": {"beats": three_beats}, "story": {"id": 7}})
        self.assertTrue(good["ok"])

        too_few = validate_film_make_payload({"film": {"beats": [{"id": "b1"}]}, "story": {"id": 7}})
        self.assertFalse(too_few["ok"])
        self.assertIn("invalid_film_beats", too_few["errors"])

        too_many = validate_film_make_payload(
            {"film": {"beats": [{"id": f"b{i}"} for i in range(9)]}, "story": {"id": 7}}
        )
        self.assertFalse(too_many["ok"])
        self.assertIn("invalid_film_beats", too_many["errors"])

        bad = validate_film_make_payload({"film": {"beats": []}, "story": "   ", "extra": True})
        self.assertFalse(bad["ok"])
        self.assertIn("unknown_fields", bad["errors"])
        self.assertIn("invalid_film_beats", bad["errors"])
        self.assertIn("invalid_story", bad["errors"])

        refused = interpret_film_exit(2, {"rule": "screen", "reason": "off_model"})
        self.assertEqual(refused["outcome"], "refused")
        self.assertFalse(refused["retry_unchanged"])
        self.assertEqual(refused["rule"], "screen")


if __name__ == "__main__":
    unittest.main()
