"""Tests for teeny_hands.stimuli_skillcheck validator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.stimuli_skillcheck import (  # noqa: E402
    FILED_SURFACES,
    MAX_FOLLOW_UP_DAYS,
    MAX_TEXT_CHARS,
    NUDGE_TEXT_CHARS,
    STIMULI_STATUSES,
    STIMULI_SURFACES,
    TAKEN_TIMEOUT_SECS,
    classify_stimuli_verb,
    interpret_stimuli_exit,
    normalize_stimulus_bare_ref,
    validate_stimuli_add_payload,
    validate_stimuli_close_payload,
    validate_stimuli_command,
    validate_stimuli_drop_follow_up_payload,
    validate_stimuli_follow_up_payload,
)


class StimuliSkillValidatorTests(unittest.TestCase):
    def test_verb_classification_constants_and_bare_ref(self) -> None:
        self.assertEqual(STIMULI_STATUSES, ("pending", "taken", "done", "filed"))
        self.assertEqual(FILED_SURFACES, ("studio",))
        self.assertIn("rent", STIMULI_SURFACES)
        self.assertEqual((MAX_TEXT_CHARS, NUDGE_TEXT_CHARS, TAKEN_TIMEOUT_SECS, MAX_FOLLOW_UP_DAYS), (4000, 16000, 3600, 90))
        for r_verb in ("take", "counts", "recent", "follow-ups"):
            self.assertEqual(classify_stimuli_verb(r_verb), "R")
        for a_verb in ("add", "settle", "release", "close", "follow-up", "drop-follow-up", "due"):
            self.assertEqual(classify_stimuli_verb(a_verb), "A")

        self.assertEqual(normalize_stimulus_bare_ref(" x:12345 "), "12345")
        self.assertEqual(normalize_stimulus_bare_ref("studio:pitch-1"), "studio:pitch-1")

    def test_validate_stimuli_command_enforces_bounds_and_claim_flag(self) -> None:
        tk = validate_stimuli_command("hands/stimuli take --max 25 --chars 10000")
        self.assertTrue(tk["ok"])
        self.assertTrue(tk["claims_batch"])
        self.assertEqual((tk["max"], tk["chars"]), (25, 10000))

        rec = validate_stimuli_command("hands/stimuli recent --max 40 --chars=200")
        self.assertTrue(rec["ok"])
        self.assertFalse(rec["claims_batch"])
        self.assertEqual((rec["max"], rec["chars"]), (40, 200))

        stl = validate_stimuli_command("hands/stimuli settle a1b2c3d4e5f6")
        self.assertTrue(stl["ok"])
        self.assertEqual(stl["tick"], "a1b2c3d4e5f6")

        cls = validate_stimuli_command("hands/stimuli close")
        self.assertTrue(cls["ok"])
        self.assertTrue(cls["takes_body"])

        self.assertEqual(validate_stimuli_command("hands/stimuli take --chars 499")["reason"], "invalid_chars")
        self.assertEqual(validate_stimuli_command("hands/stimuli recent --max 501")["reason"], "invalid_max")
        self.assertEqual(validate_stimuli_command("hands/stimuli settle")["reason"], "missing_tick")
        self.assertEqual(validate_stimuli_command("hands/stimuli add --surface x")["reason"], "body_must_use_stdin")
        self.assertEqual(validate_stimuli_command("DRY_RUN=0 hands/stimuli counts")["reason"], "env_override_forbidden")

    def test_payload_validators_and_exit_interpreter(self) -> None:
        self.assertTrue(
            validate_stimuli_add_payload(
                {"surface": "x", "kind": "mention", "ref": "99", "text": "hello there", "payload": {"url": "https://x"}}
            )["ok"]
        )
        bad_add = validate_stimuli_add_payload(
            {"surface": "unknown", "kind": " ", "ref": "", "text": " ", "payload": [1, 2]}
        )
        self.assertEqual(
            set(bad_add["errors"]),
            {"invalid_surface", "invalid_kind", "invalid_ref", "invalid_text", "invalid_payload"},
        )

        self.assertTrue(validate_stimuli_close_payload({"surface": "mail", "ref": "msg-42"})["ok"])
        self.assertIn("invalid_surface", validate_stimuli_close_payload({"surface": "nope", "ref": "1"})["errors"])

        self.assertTrue(
            validate_stimuli_follow_up_payload({"about": "check deploy", "in_hours": 12, "ref": "gh:10"})["ok"]
        )
        self.assertIn(
            "invalid_due",
            validate_stimuli_follow_up_payload({"about": "check", "in_hours": True})["errors"],
        )

        self.assertTrue(validate_stimuli_drop_follow_up_payload({"id": 4})["ok"])
        self.assertTrue(validate_stimuli_drop_follow_up_payload({"ref": "x:99"})["ok"])
        self.assertIn("missing_id_or_ref", validate_stimuli_drop_follow_up_payload({"ref": " "})["errors"])

        self.assertEqual(interpret_stimuli_exit(0, {"pending": 3})["outcome"], "ok")


if __name__ == "__main__":
    unittest.main()
