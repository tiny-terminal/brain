"""Tests for teeny_hands.video_skillcheck validator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.video_skillcheck import (  # noqa: E402
    MAX_PROMPT_CHARS,
    MAX_SHOT_PROMPT_CHARS,
    MAX_SKIT_SHOTS,
    MAX_VIDEO_LIST,
    VALID_ASPECTS,
    classify_video_verb,
    interpret_video_exit,
    resolve_video_verb,
    validate_clip_payload,
    validate_remake_drop_payload,
    validate_skit_payload,
    validate_video_command,
)


class VideoSkillValidatorTests(unittest.TestCase):
    def test_verb_and_flavor_step_classification(self):
        self.assertEqual(MAX_VIDEO_LIST, 100)
        self.assertEqual(MAX_SKIT_SHOTS, 4)
        self.assertEqual(MAX_SHOT_PROMPT_CHARS, 900)
        self.assertEqual(VALID_ASPECTS, frozenset({"16:9", "9:16", "1:1"}))

        for read_verb in ("flavors", "list", "get"):
            self.assertEqual(classify_video_verb(read_verb), "R")
        for acting in (
            "generate",
            "clip make",
            "skit",
            "skit make",
            "remake",
            "remake keys",
            "remake render",
            "remake drop",
            "remake-keys",
            "remake-drop",
        ):
            self.assertEqual(classify_video_verb(acting), "A")

        self.assertEqual(resolve_video_verb("generate"), ("clip", "make", "A"))
        self.assertEqual(resolve_video_verb("skit"), ("skit", "make", "A"))
        self.assertEqual(resolve_video_verb("remake"), ("remake", "render", "A"))

        # clip has no default_step, and scenes is image-only
        with self.assertRaises(ValueError):
            classify_video_verb("clip")
        with self.assertRaises(ValueError):
            classify_video_verb("scenes")

    def test_validate_video_command_enforces_cli_and_shell_fences(self):
        self.assertTrue(validate_video_command("hands/video flavors")["ok"])
        self.assertEqual(validate_video_command("hands/video list --max 25")["max"], 25)
        self.assertEqual(validate_video_command("hands/video get 42")["id"], 42)
        self.assertTrue(validate_video_command("hands/video clip \
 make")["takes_body"])
        self.assertEqual(validate_video_command("hands/video remake")["step"], "render")
        self.assertEqual(validate_video_command("hands/video remake-drop")["step"], "drop")

        self.assertEqual(validate_video_command("hands/video clip")["reason"], "missing_flavor_step")
        self.assertEqual(validate_video_command("hands/video clip bogus")["reason"], "unknown_flavor_step")
        self.assertEqual(validate_video_command("hands/video scenes")["reason"], "image_only_verb")
        self.assertEqual(validate_video_command("hands/video list --max 101")["reason"], "invalid_max")
        self.assertEqual(validate_video_command("hands/video get 0")["reason"], "invalid_asset_id")
        self.assertEqual(validate_video_command("hands/video clip make --prompt hi")["reason"], "body_must_use_stdin")
        self.assertEqual(validate_video_command("DRY_RUN=0 hands/video flavors")["reason"], "env_override_forbidden")
        self.assertEqual(validate_video_command("hands/video flavors | cat")["reason"], "chained_command_forbidden")
        self.assertEqual(validate_video_command("hands/video list --api-key=abc")["reason"], "secret_argument_forbidden")

    def test_payload_validators_and_exit_interpreter(self):
        self.assertEqual(MAX_PROMPT_CHARS, 1500)
        self.assertTrue(validate_clip_payload({"prompt": "Teeny waves", "image_prompt": "Teeny standing"})["ok"])
        self.assertIn("unexpected_fields", validate_clip_payload({"prompt": "ok", "extra": 1})["errors"])
        self.assertIn("invalid_prompt", validate_clip_payload({"prompt": "p" * 1501})["errors"])
        self.assertIn(
            "invalid_image_prompt",
            validate_clip_payload({"prompt": "ok", "image_prompt": "i" * 1501})["errors"],
        )

        good_skit = {
            "shots": [{"prompt": "Teeny types at a desk", "seconds": 5}],
            "aspect": "16:9",
            "story": "late-night deploy",
            "logline": "Teeny ships at midnight",
            "look": {"teeny": "yellow round robot"},
        }
        self.assertTrue(validate_skit_payload(good_skit)["ok"])
        self.assertIn(
            "invalid_shot_seconds",
            validate_skit_payload({**good_skit, "shots": [{"prompt": "ok", "seconds": 12}]})["errors"],
        )
        self.assertIn(
            "invalid_shots_count",
            validate_skit_payload({**good_skit, "shots": []})["errors"],
        )

        self.assertTrue(validate_remake_drop_payload({"remake_id": 7})["ok"])
        self.assertFalse(validate_remake_drop_payload({"remake_id": "rmk-7"})["ok"])
        self.assertFalse(validate_remake_drop_payload({"remake_id": 0})["ok"])
        self.assertFalse(validate_remake_drop_payload({"remake_id": 7, "force": True})["ok"])

        refused = interpret_video_exit(2, {"rule": "cap", "reason": "daily skit cap spent"})
        self.assertEqual(refused["status"], "refused")
        self.assertFalse(refused["retry_unchanged"])
        self.assertEqual(refused["rule"], "cap")


if __name__ == "__main__":
    unittest.main()
