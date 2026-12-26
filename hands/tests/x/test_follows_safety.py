"""Safety tests for hands/lib/teeny_hands/x/follows.py."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from . import support  # noqa: F401
from teeny_hands import hand
from teeny_hands.x import follows

T0 = 1_789_369_200.0


class XFollowsSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("DRY_RUN=0\n", encoding="utf-8")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_from_delivery_handles_epoch_zero_rejects_bool_ids_and_clamps_overflow_followers(self) -> None:
        # Epoch 0.0 (1970-01-01T00:00:00Z) must not fall through `or hand.now()`!
        ev = follows.from_delivery({
            "data": {
                "event_type": follows.FOLLOW,
                "created_at": "1970-01-01T00:00:00Z",
                "payload": {
                    "source": {
                        "id": "42",
                        "username": "alice\ud800",
                        "public_metrics": {"followers_count": 1 << 64},
                        "verified": "not-a-bool",
                    },
                    "target": {"id": "999"},
                },
            }
        }, "999")
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["at"], 0.0)
        self.assertEqual(ev[0]["username"], "alice?")
        self.assertNotIn("followers", ev[0])
        self.assertNotIn("verified", ev[0])

        # Boolean IDs must not coerce to "True"
        bool_ev = follows.from_delivery({
            "data": {
                "event_type": follows.FOLLOW,
                "payload": {"source": {"id": True}, "target": {"id": "999"}},
            }
        }, "999")
        self.assertEqual(bool_ev, [])

    def test_record_skips_non_finite_timestamps_overflow_counts_and_scrubs_surrogates(self) -> None:
        counts = follows.record([
            "not-a-dict",  # type: ignore[list-item]
            {"kind": follows.FOLLOW, "userId": "u1", "at": float("nan")},
            {"kind": follows.FOLLOW, "userId": "u1", "at": float("inf")},
            {"kind": follows.FOLLOW, "userId": "u1", "at": 10**400},
            {"kind": follows.FOLLOW, "userId": True, "at": T0},
            {
                "kind": follows.FOLLOW,
                "userId": "u1\ud800",
                "username": "bob\ud800",
                "at": T0,
                "followers": 1 << 63,
                "verified": "yes",
            },
        ])
        self.assertEqual(counts, {"followed": 1})
        self.assertEqual(follows.follow_state(["u1?", True, ""]), {"u1?": True})  # type: ignore[list-item]

        # Older event after valid finite event must be counted stale
        stale = follows.record([{"kind": follows.UNFOLLOW, "userId": "u1?", "at": T0 - 10}])
        self.assertEqual(stale, {"stale": 1})
        self.assertEqual(follows.follow_state(["u1?"]), {"u1?": True})


if __name__ == "__main__":
    unittest.main()
