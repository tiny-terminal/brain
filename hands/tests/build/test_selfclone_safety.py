"""Safety and edge-case tests for teeny_hands.build.selfclone."""

from __future__ import annotations

import shutil
import unittest
from unittest import mock

from .test_selfclone import SelfScratch
from teeny_hands import hand
from teeny_hands.build import selfclone


class SelfCloneSafetyTest(SelfScratch):
    def test_sync_refuses_regular_file_or_symlinks_at_worktree(self) -> None:
        self.tree.parent.mkdir(parents=True, exist_ok=True)
        self.tree.write_text("regular file, not a clone\n", encoding="utf-8")
        with self.assertRaises(hand.Refused) as ctx:
            selfclone.sync()
        self.assertEqual(ctx.exception.detail.get("rule"), "not_the_clone")
        self.tree.unlink()

        self.tree.symlink_to(self.root / "missing-target")
        with self.assertRaises(hand.Refused) as ctx:
            selfclone.sync()
        self.assertEqual(ctx.exception.detail.get("rule"), "not_the_clone")
        self.tree.unlink()

        outside = self.root / "outside-empty"
        outside.mkdir()
        self.tree.symlink_to(outside)
        with self.assertRaises(hand.Refused) as ctx:
            selfclone.sync()
        self.assertEqual(ctx.exception.detail.get("rule"), "not_the_clone")
        self.assertEqual(list(outside.iterdir()), [])
        self.tree.unlink()

    def test_park_handles_empty_nested_git_dir_and_file_named_main(self) -> None:
        selfclone.sync()
        self.clone_git("checkout", "-q", "-b", "teeny/self-empty-nested")
        nested_git = self.tree / "subrepo" / ".git"
        nested_git.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.tree / "subrepo", True)
        out = selfclone.sync()
        self.assertEqual((out["branch"], out["parked"]), ("main", "teeny/self-empty-nested"))
        shutil.rmtree(self.tree / "subrepo", ignore_errors=True)

        self.clone_git("checkout", "-q", "-b", "teeny/self-file-named-main")
        (self.tree / "main").write_text("a file named main\n", encoding="utf-8")
        out2 = selfclone.sync()
        self.assertEqual((out2["branch"], out2["parked"], out2["state"]), ("main", "teeny/self-file-named-main", "synced"))

    def test_write_record_cleans_up_temp_file_on_replace_error(self) -> None:
        with mock.patch("os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                selfclone._write_record({"state": "synced"})
        self_dir = self.root / "state" / "self"
        leftovers = [p.name for p in self_dir.iterdir() if ".tmp" in p.name] if self_dir.exists() else []
        self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()
