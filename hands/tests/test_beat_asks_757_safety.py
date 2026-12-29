"""Safety tests for hands/lib/teeny_hands/beat_asks.py."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands import beat_asks, hand  # noqa: E402

T0 = 1_789_369_200.0


class BeatAsksSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("SAFETY_JUDGE=0\n", encoding="utf-8")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_record_rejects_empty_or_non_string_ref_and_trims_valid_ref(self) -> None:
        for bad_ref in (None, "", "   ", 123, True):
            with self.subTest(ref=bad_ref), self.assertRaises(hand.HandError):
                beat_asks.record("pitch_x", bad_ref, "pitch idea")  # type: ignore[arg-type]

        ask_id = beat_asks.record("pitch_x", " pitch:abc123 ", "about\ud800text")
        self.assertEqual(beat_asks.record("pitch_x", "pitch:abc123", "about"), ask_id)
        closed = beat_asks.refresh()
        self.assertEqual(closed, [])
        waiting = beat_asks.waiting()
        self.assertEqual(len(waiting), 1)
        self.assertEqual(waiting[0]["ref"], "pitch:abc123")
        self.assertEqual(waiting[0]["last"], "on the studio's desk")

    def test_refresh_handles_unicode_digits_and_i64_overflow_refs_without_crashing(self) -> None:
        beat_asks.record("hand_to_mind", "request:²", "unicode superscript digit")
        beat_asks.record("queue_task", "task:" + "9" * 30, "overflow task id")
        beat_asks.record("queue_task", "task:" + "9" * 5000, "over str digits limit")
        closed = beat_asks.refresh()
        self.assertEqual(len(closed), 3)
        self.assertTrue(all(c["ended"] == "its ref names no ledger" for c in closed))

    def test_closed_since_rejects_bool_or_non_finite_timestamps(self) -> None:
        for bad_since in (True, False, float("nan"), float("inf"), 10**400):
            with self.subTest(since=repr(bad_since)), self.assertRaises(hand.HandError):
                beat_asks.closed_since(bad_since)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
