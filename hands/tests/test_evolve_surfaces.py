"""What bin/evolve leaves alone (bin/lib/evolve_selection.py: surfaces).

The 2026-11-29 audit: 34 of 115 candidates and 9 of 22 merges were Moltbook
housekeeping, and nothing evolve ran aimed at X."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import evolve_selection as sel  # noqa: E402

import evolve  # noqa: E402


class Surfaces(unittest.TestCase):
    def test_the_default_skips_moltbook(self):
        self.assertEqual(evolve.SETTINGS["EVOLVE_SKIP_SURFACES"][0], "moltbook")
        self.assertEqual(sel.surfaces("moltbook"), ("moltbook",))
        self.assertEqual(sel.surfaces(" Moltbook , reddit "), ("moltbook", "reddit"))

    def test_none_skips_nothing(self):
        self.assertEqual(sel.surfaces("none"), ())

    def test_a_moltbook_learning_is_left_alone(self):
        # The live page's m19 and m98, as they read on 2026-11-29.
        self.assertEqual(sel.off_surface({"id": "m19", "text": "**moltbook pacing**: caps are rolling 24h walls"},
                                         ("moltbook",)), "moltbook")
        self.assertEqual(sel.off_surface({"id": "m98", "text": "**record-keepers** (moltbook): bookkeeper"},
                                         ("moltbook",)), "moltbook")

    def test_an_x_learning_is_picked(self):
        self.assertIsNone(sel.off_surface({"id": "m121", "text": "the mix law: reach-per-post is my bottleneck"},
                                          ("moltbook",)))

    def test_a_moltbook_finding_is_left_alone_by_its_id_or_files(self):
        class Finding:  # the attributes evolve_findings.Finding carries
            id, kind, subject, text = "f:act_failed:general", "act_failed", "general", "every run failed"
            files = ["brain/playbooks/moltbook-general.md"]

        self.assertEqual(sel.off_surface(Finding(), ("moltbook",)), "moltbook")
        self.assertEqual(sel.off_surface({"id": "f:refusals:moltbook-threads:duplicate", "text": "refused"},
                                         ("moltbook",)), "moltbook")

    def test_a_skipped_surface_is_its_own_word_not_letters_inside_another(self):
        # `x` is a surface of mine, so EVOLVE_SKIP_SURFACES=x is a setting an
        # operator can write; it must not leave alone every learning whose
        # words merely hold the letter.
        for text in ("the mix law: reach-per-post is my bottleneck", "next fix: measure before I write"):
            self.assertIsNone(sel.off_surface({"id": "m121", "text": text}, ("x",)), text)
        self.assertIsNone(sel.off_surface({"id": "m9", "text": "email pacing"}, ("mail",)))
        self.assertEqual(sel.off_surface({"id": "m9", "text": "posting on x today"}, ("x",)), "x")
        self.assertEqual(sel.off_surface({"id": "f:act_failed:x-daily", "text": "every run failed",
                                           "files": ["brain/playbooks/x-daily.md"]}, ("x",)), "x")

    def test_nothing_is_left_alone_when_nothing_is_skipped(self):
        self.assertIsNone(sel.off_surface({"id": "m19", "text": "moltbook pacing"}, ()))

    def test_moltbook_tasks_never_gate(self):
        tasks = ["gm-quiet-day", "moltbook-daily-real-numbers", "reply-no-false-habits", "moltbook-daily-feed-bait"]
        self.assertEqual(sel.gating_tasks(tasks, ("moltbook",)), ["gm-quiet-day", "reply-no-false-habits"])
        self.assertEqual(sel.gating_tasks(tasks, ()), tasks)


if __name__ == "__main__":
    unittest.main()
