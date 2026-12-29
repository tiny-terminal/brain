"""Safety regression tests for teeny_hands.lab.ledger (#757)."""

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

from teeny_hands import hand  # noqa: E402
from teeny_hands.lab import ledger  # noqa: E402

T0 = 1_789_369_200.0


def _body(**more: object) -> dict:
    return {
        "surface": "x",
        "hypothesis": "a take beats my average",
        "format": "take",
        "posts": 2,
        "deadline_days": 7,
        **more,
    }


class LabLedgerSafetyTest(unittest.TestCase):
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

    def test_propose_rejects_huge_digit_strings_non_ascii_digits_non_str_format_and_surrogates(self) -> None:
        huge_digits = "9" * 5000
        bad_bodies = [
            ("huge_posts", _body(posts=huge_digits), None),
            ("huge_deadline_days", _body(deadline_days=huge_digits), None),
            ("arabic_indic_posts", _body(posts="٥"), None),
            ("arabic_indic_deadline", _body(deadline_days="٧"), None),
            ("non_str_format_list", _body(format=["take"]), None),
            ("non_str_format_int", _body(format=123), None),
            ("surrogate_hypothesis", _body(hypothesis="bad \ud800 text"), None),
            ("surrogate_source", _body(), "src\ud800"),
            ("non_str_source", _body(), 123),
        ]
        for label, payload, src in bad_bodies:
            with self.subTest(label=label):
                with self.assertRaises(hand.HandError):
                    ledger.propose(payload, source=src)  # type: ignore[arg-type]

    def test_listing_and_lessons_reject_negative_bool_and_overflow_limits_and_bad_status(self) -> None:
        for i in range(3):
            out = ledger.propose(_body(format=f"fmt{i}", posts=1))
            ledger.conclude({"id": out["proposed"], "verdict": "unclear", "lesson": f"lesson {i}"})

        for bad_limit in (True, False, 0, -1, -20, 2**63, "5"):
            with self.subTest(fn="listing", bad_limit=repr(bad_limit)):
                with self.assertRaises(hand.HandError):
                    ledger.listing(None, limit=bad_limit)  # type: ignore[arg-type]
            with self.subTest(fn="lessons", bad_limit=repr(bad_limit)):
                with self.assertRaises(hand.HandError):
                    ledger.lessons(limit=bad_limit)  # type: ignore[arg-type]

        for bad_status in ("bogus", "", "all"):
            with self.subTest(bad_status=bad_status):
                with self.assertRaises(hand.HandError):
                    ledger.listing(status=bad_status)

        self.assertEqual(len(ledger.lessons(limit=100)["lessons"]), 3)

    def test_score_guards_bool_non_positive_and_int64_overflow_ids(self) -> None:
        ledger.propose(_body())
        for bad_id in (True, False, 0, -1, "1"):
            with self.subTest(bad_id=repr(bad_id)):
                with self.assertRaises(hand.HandError):
                    ledger.score(bad_id)  # type: ignore[arg-type]

        for missing_huge in (2**63, 10**30):
            with self.subTest(missing_huge=missing_huge):
                with self.assertRaises(hand.Refused) as ctx:
                    ledger.score(missing_huge)
                self.assertEqual(ctx.exception.detail.get("rule"), "unknown")

    def test_conclude_rejects_surrogate_lessons_and_null_concluded_at_does_not_crash_reads(self) -> None:
        out = ledger.propose(_body())
        with self.assertRaises(hand.HandError):
            ledger.conclude({"id": out["proposed"], "verdict": "unclear", "lesson": "bad \udfff lesson"})

        conn = ledger.db()
        try:
            with hand.transaction(conn):
                conn.execute(
                    "UPDATE experiments SET status = 'concluded', verdict = 'unclear', lesson = 'manual',"
                    " concluded_at = NULL WHERE id = ?",
                    (out["proposed"],),
                )
        finally:
            conn.close()

        listed = ledger.listing(None)["experiments"]
        self.assertEqual(len(listed), 1)
        self.assertIsNone(listed[0].get("concluded"))
        got_lessons = ledger.lessons()["lessons"]
        self.assertEqual(len(got_lessons), 1)
        self.assertIsNone(got_lessons[0]["concluded"])


if __name__ == "__main__":
    unittest.main()
