"""Tests for teeny_hands.bounty_skillcheck reference validator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.bounty_skillcheck import (  # noqa: E402
    ALLOWED_FLAGS,
    BOUNTY_CHALLENGE_HOURS,
    BOUNTY_STATUSES,
    check_mind_bounty_command,
    classify_bounty_verb,
    interpret_bounty_exit,
    validate_pick_payload,
)


class BountySkillValidatorTests(unittest.TestCase):
    def test_verb_kinds_match_skill_table(self):
        self.assertEqual(BOUNTY_CHALLENGE_HOURS, 12)
        self.assertEqual(classify_bounty_verb("open"), "O")
        self.assertEqual(classify_bounty_verb("link"), "O")
        self.assertEqual(classify_bounty_verb("list"), "R")
        self.assertEqual(classify_bounty_verb("get"), "R")
        self.assertEqual(classify_bounty_verb("announcements"), "R")
        self.assertEqual(classify_bounty_verb("entries"), "J")
        self.assertEqual(classify_bounty_verb("claim"), "J")
        self.assertEqual(classify_bounty_verb("pay"), "J")
        self.assertEqual(classify_bounty_verb("pay-due"), "J")
        self.assertEqual(classify_bounty_verb("pick"), "A")
        self.assertIn("--moltbook", ALLOWED_FLAGS)
        self.assertIn("in_doubt", BOUNTY_STATUSES)
        with self.assertRaises(ValueError):
            classify_bounty_verb("delete")

    def test_mind_exec_fence_blocks_direct_launchers_subshells_and_preserves_quotes(self):
        for blocked_cmd, expected_reason in (
            ("hands/bounty list --status open", "exec_fence_blocked"),
            ("echo checking && ./hands/bounty announcements", "exec_fence_blocked"),
            ("DRY_RUN=0 hands/bounty pick", "env_prefix_forbidden"),
            ("env hands/bounty list", "exec_fence_blocked"),
            ("env DRY_RUN=0 hands/bounty pick", "env_prefix_forbidden"),
            ("command hands/bounty pick", "exec_fence_blocked"),
            ("nice hands/bounty pick", "exec_fence_blocked"),
            ("exec hands/bounty pick", "exec_fence_blocked"),
            ("true & hands/bounty list", "exec_fence_blocked"),
            ("(hands/bounty list)", "exec_fence_blocked"),
            ("echo $(hands/bounty list)", "exec_fence_blocked"),
            ('bash -c "hands/bounty pick"', "exec_fence_blocked"),
        ):
            res = check_mind_bounty_command(blocked_cmd)
            self.assertFalse(res["allowed"], msg=blocked_cmd)
            self.assertEqual(res["reason"], expected_reason, msg=blocked_cmd)

        self.assertTrue(check_mind_bounty_command("hands/goals list --status open")["allowed"])
        self.assertTrue(check_mind_bounty_command('printf "%s" "a;b"')["allowed"])
        self.assertTrue(check_mind_bounty_command(r"printf '%s' 'a|b' && echo a\;b")["allowed"])

    def test_validate_pick_payload_enforces_numeric_ids_tag_reasons_and_eligibility(self):
        good = validate_pick_payload(
            {
                "bounty_id": 1,
                "entry_id": 4,
                "reasons": ["clean fix", "tested"],
                "text": "Winner for bounty #1",
            }
        )
        self.assertTrue(good["ok"])
        self.assertEqual(good["errors"], [])

        good_str = validate_pick_payload(
            {
                "bounty_id": "1",
                "entry_id": "4",
                "reasons": "shipped clean fix",
                "text": "Congrats on bounty #1!",
                "prize_usdc": 10**400,
            }
        )
        self.assertTrue(good_str["ok"])

        nonnumeric = validate_pick_payload(
            {"bounty_id": "b-1", "entry_id": "e-4", "reasons": "x" * 1001, "text": "Winner"}
        )
        self.assertFalse(nonnumeric["ok"])
        self.assertIn("invalid_bounty_id", nonnumeric["errors"])
        self.assertIn("invalid_entry_id", nonnumeric["errors"])
        self.assertIn("invalid_reasons", nonnumeric["errors"])

        untagged = validate_pick_payload(
            {"bounty_id": 1, "entry_id": 4, "reasons": "solid", "text": "Winner for bounty #10"}
        )
        self.assertFalse(untagged["ok"])
        self.assertIn("missing_bounty_tag", untagged["errors"])

        bad = validate_pick_payload(
            {"bounty_id": 1, "entry_id": "", "reasons": "ok", "text": "bounty #1", "prize_usdc": True},
            past_deadline=False,
            entry_late=True,
            entry_held=True,
            entry_is_teeny=True,
        )
        self.assertFalse(bad["ok"])
        for expected in (
            "missing_entry_id",
            "before_deadline",
            "entry_late",
            "entry_held",
            "entry_belongs_to_teeny",
            "invalid_prize_usdc",
        ):
            self.assertIn(expected, bad["errors"])

    def test_interpret_bounty_exit_codes(self):
        self.assertEqual(interpret_bounty_exit(0)["outcome"], "ok")
        refused = interpret_bounty_exit(2, {"rule": "deadline", "refused": "the deadline has not passed"})
        self.assertEqual(refused["outcome"], "refused")
        self.assertFalse(refused["retry_unchanged"])
        self.assertEqual(refused["rule"], "deadline")
        self.assertEqual(refused["reason"], "the deadline has not passed")
        self.assertEqual(interpret_bounty_exit(1)["outcome"], "error")
        with self.assertRaises(TypeError):
            interpret_bounty_exit(True)


if __name__ == "__main__":
    unittest.main()
