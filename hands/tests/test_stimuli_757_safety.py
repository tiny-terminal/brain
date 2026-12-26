"""Safety tests for hands/lib/teeny_hands/stimuli.py."""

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

from teeny_hands import hand, stimuli  # noqa: E402

T0 = 1_789_369_200.0


class StimuliSafetyTest(unittest.TestCase):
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

    def test_add_has_close_and_again_normalize_whitespace_and_scrub_payload(self) -> None:
        self.assertTrue(
            stimuli.add(
                "hn",
                " comment ",
                " 42 ",
                "hello\ud800world",
                payload={"score": float("nan"), "tag": "ok\ud800", "answer": None, "values": [1, None, 3]},
            )
        )
        self.assertTrue(stimuli.has("hn", "comment", "42"))
        self.assertTrue(stimuli.has("hn", " comment ", " 42 "))
        self.assertFalse(stimuli.add("hn", "comment", "42", "duplicate"))
        self.assertEqual(stimuli.close("hn", " 42 "), 1)
        self.assertTrue(stimuli.again("hn", " comment ", " 42 ", {"retry": float("inf"), "ok": 1}))

        conn = stimuli.db()
        try:
            with hand.transaction(conn):
                conn.execute(
                    "UPDATE stimuli SET payload = '[]' WHERE id = 'hn:comment:42'"
                )
        finally:
            conn.close()
        got = stimuli.pending()
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["payload"], {})

    def test_follow_up_rejects_nan_inf_bool_and_drop_rejects_bool_or_overflow_id(self) -> None:
        os.environ["TEENY_NOW"] = "0.5"
        for bad_due in (True, float("nan"), float("inf"), float("-inf")):
            with self.subTest(due_at=bad_due), self.assertRaises(hand.HandError):
                stimuli.follow_up(bad_due, "check cli")  # type: ignore[arg-type]

        os.environ["TEENY_NOW"] = str(T0)
        created = stimuli.follow_up(T0 + 60, "check\ud800cli", ref="x:100")
        self.assertEqual(created["about"], "check?cli")
        for bad_id in (True, False, 10**25, -(10**25), "1"):
            with self.subTest(bad_id=bad_id), self.assertRaises(hand.HandError):
                stimuli.drop_follow_up(id=bad_id)  # type: ignore[arg-type]
        # Valid follow-up must remain untouched after rejected boolean id=True!
        self.assertEqual(len(stimuli.follow_ups("pending")["follow_ups"]), 1)
        self.assertEqual(stimuli.drop_follow_up(id=created["id"]), [created["id"]])


if __name__ == "__main__":
    unittest.main()
