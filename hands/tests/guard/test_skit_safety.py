"""Safety regressions for guard/skit.py: malformed story posts, lone UTF-16
surrogates and unserializable story metadata in check(), negative index in
shot_prompt(), and non-string inputs to named_in()."""

from __future__ import annotations

import unittest

from . import support
from teeny_hands.guard import skit
from .test_skit import SKIT, STORY, WORDS, allowed


class SkitSafetyTest(support.WithCore):
    def test_story_text_and_check_tolerate_non_iterable_posts(self):
        bad_story = {**STORY, "posts": 42}
        self.assertIn("robotaxi", skit.story_text(bad_story))
        self.core(allowed())
        verdict = skit.check(SKIT, WORDS, bad_story)
        self.assertTrue(verdict["ok"], verdict)
        self.assertEqual(verdict["rule"], "none")

    def test_check_never_raises_on_unserializable_or_overflow_story_ids_or_surrogates(self):
        from teeny_hands import hand

        self.core(allowed())
        weird_story = {**STORY, "id": {"nested": 1}, "topic": {"robotics", "moon"}}
        verdict = skit.check(SKIT, WORDS + " \ud800", weird_story)
        self.assertTrue(verdict["ok"], verdict)
        self.assertEqual(verdict["rule"], "none")

        self.core(allowed())
        huge_id = 1 << 63  # exceeds SQLite signed 64-bit integer max
        verdict2 = skit.check(SKIT, WORDS + " \ud800", {**STORY, "id": huge_id})
        self.assertTrue(verdict2["ok"], verdict2)

        conn = hand.db()
        try:
            rows = conn.execute("SELECT story, words FROM skit_checks ORDER BY id").fetchall()
        finally:
            conn.close()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0][0], "{'nested': 1}")
        self.assertNotIn("\ud800", rows[0][1])
        self.assertTrue(rows[0][1].endswith(" ?"))
        self.assertEqual(rows[1][0], str(huge_id))
        self.assertNotIn("\ud800", rows[1][1])

    def test_shot_prompt_negative_last_index_includes_teeny_bystander_line(self):
        kept, bad = skit.shape({**SKIT, "teeny": "it eats a chess pawn off the moon dust"})
        self.assertEqual(bad, "")
        self.assertEqual(skit.shot_prompt(kept, -1), skit.shot_prompt(kept, len(kept["shots"]) - 1))
        self.assertIn("eats a chess pawn", skit.shot_prompt(kept, -1))

    def test_named_in_handles_non_string_inputs_cleanly(self):
        self.assertFalse(skit.named_in(None, "elon musk on the moon"))  # type: ignore[arg-type]
        self.assertFalse(skit.named_in("Elon Musk", None))  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
