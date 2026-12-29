"""Tests for teeny_hands.firsts_skillcheck validator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.firsts_skillcheck import (  # noqa: E402
    classify_firsts_verb,
    highest_unannounced_round,
    is_round_milestone,
    validate_announce_payload,
)


class FirstsSkillValidatorTests(unittest.TestCase):
    def test_classify_verbs_and_round_milestone_series(self):
        self.assertEqual(classify_firsts_verb("list"), "R")
        self.assertEqual(classify_firsts_verb("due"), "R")
        self.assertEqual(classify_firsts_verb("announce"), "A")
        with self.assertRaises(ValueError):
            classify_firsts_verb("reset")

        for valid in (100, 250, 500, 1000, 2500, 5000, 10000, 25000):
            self.assertTrue(is_round_milestone(valid), valid)
        for invalid in (0, 50, 99, 150, 200, 300, 750, 1200, True):
            self.assertFalse(is_round_milestone(invalid), invalid)

    def test_highest_unannounced_round_picks_highest_crossed(self):
        self.assertEqual(highest_unannounced_round("x.followers", 2640, announced=[100, 250]), 2500)
        self.assertEqual(highest_unannounced_round("github.stars", 2640, announced=[2500]), 1000)
        self.assertIsNone(highest_unannounced_round("moltbook.karma", 85))
        with self.assertRaises(ValueError):
            highest_unannounced_round("reddit.karma", 500)

    def test_validate_announce_payload_enforces_xor_and_round_values(self):
        ok_first = validate_announce_payload({"text": "shipped our first crate", "first": "first-crate"})
        self.assertTrue(ok_first["ok"])

        ok_round = validate_announce_payload(
            {"text": "crossed 2500 followers", "round": {"metric": "x.followers", "value": 2500}}
        )
        self.assertTrue(ok_round["ok"])

        both = validate_announce_payload({"text": "hi", "first": "a", "round": 100})
        self.assertFalse(both["ok"])
        self.assertIn("must_specify_exactly_one_of_first_or_round", both["errors"])

        bad_round = validate_announce_payload({"text": "hi", "round": 333})
        self.assertFalse(bad_round["ok"])
        self.assertIn("invalid_round_milestone", bad_round["errors"])


if __name__ == "__main__":
    unittest.main()
