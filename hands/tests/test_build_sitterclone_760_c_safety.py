"""Safety tests for hands/lib/teeny_hands/build/sitterclone.py."""

from __future__ import annotations

import unittest

from teeny_hands import hand
from teeny_hands.build import sitterclone


class BuildSittercloneSafety760Test(unittest.TestCase):
    def test_place_and_prepare_reject_traversal_bad_job_ids_and_invalid_shas(self) -> None:
        good_place = sitterclone.place("pr-42")
        self.assertIn("sitter/home/repo-pr-42", repr(good_place))

        for bad_job in ("", "   ", "../secrets", "a/b", "job..2", ".hidden", "job\x001", "a" * 65, None, 42):
            with self.subTest(job=bad_job), self.assertRaises(hand.HandError):
                sitterclone.place(bad_job)  # type: ignore[arg-type]

        valid_sha = "a" * 40
        for bad_sha in ("", "not-a-sha", "A" * 40, "-p", "a" * 39, "a" * 41, None):
            with self.subTest(sha=bad_sha), self.assertRaises(hand.HandError):
                sitterclone.prepare("pr-1", "teeny/fix", bad_sha, False)  # type: ignore[arg-type]

        with self.assertRaises(hand.HandError):
            sitterclone.prepare("pr-1", "   ", valid_sha, False)

    def test_ship_validates_prepared_mapping_message_and_resolved_sequence(self) -> None:
        sha = "b" * 40
        base_prepared = {"job": "pr-1", "branch": "teeny/fix", "head": sha, "tree": sha}

        for bad_prep in (None, "not-a-dict", {}, {"job": "pr-1", "branch": "b", "head": sha}):
            with self.subTest(prep=bad_prep), self.assertRaises(hand.HandError):
                sitterclone.ship(bad_prep, "I fix it")  # type: ignore[arg-type]

        for bad_msg in ("", "   ", "bad\x00msg", "surrogate\ud800msg", None):
            with self.subTest(msg=bad_msg), self.assertRaises(hand.HandError):
                sitterclone.ship(base_prepared, bad_msg)  # type: ignore[arg-type]

        # A bare string for `resolved` previously iterated character-by-character via set("foo.py")
        for bad_resolved in ("foo.py", 123, [123], [{"bad": 1}]):
            with self.subTest(resolved=bad_resolved), self.assertRaises(hand.HandError):
                sitterclone.ship(base_prepared, "I fix it", resolved=bad_resolved)


if __name__ == "__main__":
    unittest.main()
