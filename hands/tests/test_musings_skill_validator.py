"""Tests for teeny_hands.musings_skillcheck validator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.musings_skillcheck import (  # noqa: E402
    DEFAULT_ANSWERS,
    DEFAULT_TEMPERATURE,
    DEFAULT_TOKENS,
    KEEP_DAYS,
    MAX_TEMPERATURE,
    MAX_TOKENS,
    MOST_ANSWERS,
    classify_musings_verb,
    interpret_musings_exit,
    validate_musings_command,
    validate_tinker_muser_checkpoint,
)


class MusingsSkillValidatorTests(unittest.TestCase):
    def test_verb_classification_constants_and_checkpoint_guard(self) -> None:
        self.assertEqual((MOST_ANSWERS, DEFAULT_ANSWERS, DEFAULT_TEMPERATURE, DEFAULT_TOKENS), (32, 5, 0.9, 400))
        self.assertEqual((MAX_TEMPERATURE, MAX_TOKENS, KEEP_DAYS), (2.0, 2000, 3))
        self.assertEqual(classify_musings_verb("INSTRUCTIONS"), "R")
        with self.assertRaises(ValueError):
            classify_musings_verb("post")

        self.assertTrue(
            validate_tinker_muser_checkpoint("tinker://run-2026:12/sampler_weights/step-400.ckpt")
        )
        self.assertFalse(validate_tinker_muser_checkpoint("https://example.com/model"))
        self.assertFalse(validate_tinker_muser_checkpoint("tinker://run/weights/step-1"))
        self.assertFalse(validate_tinker_muser_checkpoint(""))

    def test_validate_musings_command_enforces_bounds_and_shell_fences(self) -> None:
        res = validate_musings_command('hands/musings "write three weird thoughts about midnight"')
        self.assertTrue(res["ok"])
        self.assertEqual((res["n"], res["temperature"], res["tokens"]), (5, 0.9, 400))
        self.assertFalse(res["takes_body"])

        tuned = validate_musings_command(
            'hands/musings "riff on compilers" --n 12 --temperature=1.15 --tokens 600'
        )
        self.assertTrue(tuned["ok"])
        self.assertEqual((tuned["n"], tuned["temperature"], tuned["tokens"]), (12, 1.15, 600))

        dashed = validate_musings_command('hands/musings --n 2 -- "- bullet prompt"')
        self.assertTrue(dashed["ok"])
        self.assertEqual(dashed["instructions"], "- bullet prompt")

        self.assertTrue(validate_musings_command("hands/musings --help")["ok"])
        self.assertEqual(validate_musings_command("hands/musings")["reason"], "missing_instructions")
        self.assertEqual(validate_musings_command('hands/musings "   "')["reason"], "empty_instructions")
        self.assertEqual(validate_musings_command('hands/musings "hi" --n 0')["reason"], "invalid_n")
        self.assertEqual(validate_musings_command('hands/musings "hi" --n 33')["reason"], "invalid_n")
        self.assertEqual(
            validate_musings_command('hands/musings "hi" --temperature 2.1')["reason"],
            "invalid_temperature",
        )
        self.assertEqual(
            validate_musings_command('hands/musings "hi" --temperature nan')["reason"],
            "invalid_temperature",
        )
        self.assertEqual(validate_musings_command('hands/musings "hi" --tokens 2001')["reason"], "invalid_tokens")
        self.assertEqual(
            validate_musings_command('DRY_RUN=0 hands/musings "hi"')["reason"],
            "env_override_forbidden",
        )
        self.assertEqual(
            validate_musings_command('hands/musings "hi" --tinker-api-key=abc')["reason"],
            "secret_argument_forbidden",
        )
        self.assertEqual(
            validate_musings_command('hands/musings "hi" | head')["reason"],
            "chained_command_forbidden",
        )

    def test_exit_interpreter(self) -> None:
        off = interpret_musings_exit(0, {"status": "off", "musings": [], "note": "TINKER_MUSER names no model"})
        self.assertEqual(off["outcome"], "off")
        self.assertEqual(off["reason"], "TINKER_MUSER names no model")

        ok = interpret_musings_exit(0, {"status": "ok", "musings": ["hello"]})
        self.assertEqual(ok["outcome"], "ok")

        refused = interpret_musings_exit(2, {"rule": "cap", "refused": "today's 500 musings are spent"})
        self.assertEqual(refused["outcome"], "refused")
        self.assertEqual(refused["rule"], "cap")


if __name__ == "__main__":
    unittest.main()
