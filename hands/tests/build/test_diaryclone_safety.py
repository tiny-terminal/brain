"""Safety and edge-case tests for teeny_hands.build.diaryclone."""

from __future__ import annotations

import unittest

from .test_diaryclone import DiaryScratch
from teeny_hands import hand
from teeny_hands.build import diaryclone, mindclone


class DiaryCloneSafetyTest(DiaryScratch):
    def setUp(self) -> None:
        super().setUp()
        diaryclone.prepare()

    def test_commit_refuses_control_chars_and_lone_surrogates_in_message(self) -> None:
        self.edit({"mind/log.md": "hello\n"})
        for bad in ("mind: cr\rtrailer", "mind: nul\x00byte", "mind: esc\x1b[31m", "mind: \ud800"):
            with self.subTest(message=bad):
                err = self.refused(bad)
                self.assertEqual(err.detail.get("rule"), "message")

    def test_outside_rejects_empty_dot_and_control_char_segments_under_mind(self) -> None:
        bad_paths = ["mind/", "mind/.", "mind/./a.md", "mind//a.md", "mind/a\rb.md", "mind/a\x00b.md"]
        self.assertEqual(diaryclone._outside(bad_paths), bad_paths)
        self.assertEqual(diaryclone._outside(["mind/log.md", "mind/2026/notes.md"]), [])

    def test_onto_recovers_from_corrupt_leftover_onto_index_and_repo_validates_slug(self) -> None:
        with mindclone.at(diaryclone.DIARY):
            stale = mindclone.scratch() / "onto-index"
            stale.parent.mkdir(parents=True, exist_ok=True)
            stale.write_bytes(b"corrupt-git-index")
        self.edit({"mind/log.md": "clean push after corrupt index\n"})
        out = diaryclone.commit("mind: clean push")
        self.assertEqual(self.origin_file("mind/log.md"), "clean push after corrupt index\n")
        self.assertEqual(out["files"], ["mind/log.md"])

        self.configure(RECEIPTS_REPO="  tiny-terminal/diary  ")
        self.assertEqual(diaryclone.repo(), "tiny-terminal/diary")
        self.configure(RECEIPTS_REPO="../evil")
        with self.assertRaises(hand.HandError):
            diaryclone.repo()


if __name__ == "__main__":
    unittest.main()
