"""Safety and immutability regression tests for hands/lib/teeny_hands/moltbook/dispatch_seeds.py."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from teeny_hands.moltbook import dispatch_seeds

UUID_A = "e5b91df3-0118-4465-a65a-934f9522bb99"
UUID_B = "7cf7928e-4e28-48bf-92fe-6d3486821630"


def _valid_comment(**overrides: object) -> dict:
    base = {
        "key": "seed-1",
        "post_id": UUID_A,
        "parent_id": UUID_B,
        "expires_at": "2026-11-30T23:59:59Z",
        "why": "valid test seed",
        "body": "hello thread",
    }
    base.update(overrides)
    return base


def _valid_post(**overrides: object) -> dict:
    base = {
        "key": "seed-post-1",
        "submolt": "general",
        "title": "shipped a corpus test",
        "format": "finding",
        "expires_at": "2026-11-26T23:59:59Z",
        "why": "valid post seed",
        "body": "line one\nline two",
    }
    base.update(overrides)
    return base


class MoltbookDispatchSeedsSafetyTest(unittest.TestCase):
    def test_shipped_seeds_are_immutable_mappings(self) -> None:
        self.assertIsInstance(dispatch_seeds.SEEDS, tuple)
        self.assertGreater(len(dispatch_seeds.SEEDS), 0)
        for seed in dispatch_seeds.SEEDS:
            with self.assertRaises(TypeError):
                seed["body"] = "mutated"  # type: ignore[index]

    def test_freeze_seeds_accepts_valid_comment_and_post_and_freezes_copies(self) -> None:
        raw_comment = _valid_comment()
        raw_post = _valid_post()
        frozen = dispatch_seeds.freeze_seeds((raw_comment, raw_post))
        raw_comment["body"] = "mutated original"
        self.assertEqual(frozen[0]["body"], "hello thread")
        with self.assertRaises(TypeError):
            frozen[0]["why"] = "changed"  # type: ignore[index]

    def test_freeze_seeds_rejects_duplicates_trailing_newlines_control_chars_and_bad_shapes(self) -> None:
        bad_batches = (
            (_valid_comment(), _valid_comment()),  # duplicate key
            (_valid_comment(post_id=f"{UUID_A}\n"),),  # trailing newline UUID bypass
            (_valid_comment(parent_id="short-id"),),
            (_valid_comment(expires_at="2026-11-30T23:59:59"),),  # missing explicit Z
            (_valid_comment(expires_at="2026-11-30Z"),),  # date-only without T time
            (_valid_comment(expires_at="not-a-dateZ"),),
            (_valid_comment(why="bad\nwhy"),),
            (_valid_comment(body="bad\x00body"),),
            (_valid_comment(body="bad\ud800surrogate"),),
            (_valid_comment(extra="field"),),
            (_valid_post(submolt="General\n"),),
            (_valid_post(submolt="a"),),
            (_valid_post(submolt="a" * 31),),
            (_valid_post(submolt="m/general"),),
            (_valid_post(format=""),),
            (_valid_post(format="finding\n"),),
            (_valid_post(format="Finding"),),
            (_valid_post(format="1finding"),),
            (_valid_post(format="a" * 33),),
            (_valid_post(format="bad\x00fmt"),),
            (_valid_post(title="bad\ntitle"),),
            (_valid_post(post_id=UUID_A),),
            ({"key": 123},),  # non-str value
        )
        for batch in bad_batches:
            with self.subTest(batch=repr(batch)[:80]):
                with self.assertRaises(ValueError):
                    dispatch_seeds.freeze_seeds(batch)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
