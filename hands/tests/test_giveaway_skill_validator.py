"""Tests for teeny_hands.giveaway_skillcheck reference validator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.giveaway_skillcheck import (  # noqa: E402
    MAX_WINNERS,
    ROUND_FORMATS,
    check_mind_giveaway_command,
    classify_giveaway_verb,
    interpret_giveaway_exit,
    validate_open_round_payload,
)


class GiveawaySkillValidatorTests(unittest.TestCase):
    def test_verb_kinds_match_skill_reference(self):
        self.assertEqual(MAX_WINNERS, 99)
        self.assertEqual(ROUND_FORMATS, frozenset({"drop", "milestone", "challenge"}))
        self.assertEqual(classify_giveaway_verb("open"), "A")
        self.assertEqual(classify_giveaway_verb("judge"), "A")
        self.assertEqual(classify_giveaway_verb("status"), "R")
        self.assertEqual(classify_giveaway_verb("announcements"), "R")
        for job_verb in ("entries", "draw", "settle", "clawback", "due"):
            self.assertEqual(classify_giveaway_verb(job_verb), "J")
        with self.assertRaises(ValueError):
            classify_giveaway_verb("cancel")

    def test_mind_exec_fence_blocks_all_executable_positions(self):
        for cmd, reason in (
            ("hands/giveaway status", "exec_fence_blocked"),
            ("DRY_RUN=0 hands/giveaway open", "env_prefix_forbidden"),
            ("env hands/giveaway announcements", "exec_fence_blocked"),
            ("true & ./hands/giveaway due", "exec_fence_blocked"),
            ("echo $(hands/giveaway status)", "unsupported_shell_syntax"),
            ('bash -c "hands/giveaway draw 1"', "exec_fence_blocked"),
        ):
            res = check_mind_giveaway_command(cmd)
            self.assertFalse(res["allowed"], msg=cmd)
            self.assertEqual(res["reason"], reason, msg=cmd)

        self.assertTrue(check_mind_giveaway_command('printf "%s" "a;b"')["allowed"])
        self.assertTrue(check_mind_giveaway_command("hands/brief next")["allowed"])

    def test_validate_open_round_payload_and_exit_interpreter(self):
        drop = validate_open_round_payload(
            {
                "format": "drop",
                "pool_tiny": "1000",
                "winners": 4,
                "best_reply_tiny": "200",
                "prompt": "Show your best terminal trick",
                "deadline_hours": 24,
                "text": "Tiny Drop #4 is open!",
            }
        )
        self.assertTrue(drop["ok"])

        challenge = validate_open_round_payload(
            {
                "format": "challenge",
                "pool_tiny": 500,
                "winners": 0,
                "best_reply_tiny": 500,
                "prompt": "Golf this parser",
                "deadline_hours": 12,
                "text": "Challenge drop #5",
            }
        )
        self.assertTrue(challenge["ok"])

        uneven = validate_open_round_payload(
            {
                "format": "drop",
                "pool_tiny": "1000",
                "winners": 3,
                "best_reply_tiny": "0",
                "prompt": "hi",
                "text": "",
            }
        )
        self.assertFalse(uneven["ok"])
        self.assertIn("uneven_winner_split", uneven["errors"])
        self.assertIn("missing_text", uneven["errors"])
        self.assertIn("requires_exactly_one_deadline_field", uneven["errors"])

        ref = interpret_giveaway_exit(2, {"rule": "seed_not_final", "refused": "the seed is not final yet"})
        self.assertEqual(ref["outcome"], "refused")
        self.assertEqual(ref["reason"], "the seed is not final yet")


if __name__ == "__main__":
    unittest.main()
