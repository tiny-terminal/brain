"""Safety tests for hands/lib/teeny_hands/remake/ledger.py (#757)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from teeny_hands import hand  # noqa: E402
from teeny_hands.remake import ledger  # noqa: E402

T0 = 1_795_000_000.0
MAX_I64 = (1 << 63) - 1
MIN_I64 = -(1 << 63)


class RemakeLedgerSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("DRY_RUN=0\nSAFETY_JUDGE=0\n", encoding="utf-8")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        os.environ.pop("DRY_RUN", None)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_finish_rejects_unknown_or_injected_columns(self) -> None:
        row_id = ledger.claim("tt-7300", "glm-5.3-flash", 3)
        self.assertIsNotNone(row_id)
        for bad_col in ("at", "id", "stage = 'done', ok", "1=1; --"):
            with self.subTest(col=bad_col):
                with self.assertRaises(ValueError):
                    ledger.finish(row_id, **{bad_col: "x"})

    def test_finish_clamps_64bit_int_overflow_and_ignores_bool_or_huge_rowid(self) -> None:
        row_id = ledger.claim("tt-7300", "glm-5.3-flash", 3)
        self.assertIsNotNone(row_id)
        # Empty fields must not fail or alter the row.
        ledger.finish(row_id)
        # Bool or oversized row_id must not touch row 1 or raise OverflowError.
        ledger.finish(True, stage="done", ok=1)
        ledger.finish(10**30, stage="done", ok=1)
        conn = hand.db()
        try:
            row = conn.execute("SELECT stage, ok FROM remake_studies WHERE id = ?", (row_id,)).fetchone()
            self.assertEqual((row["stage"], row["ok"]), ("pending", 0))
        finally:
            conn.close()

        # Oversized spend metrics must be clamped to SQLite signed 64-bit bounds rather than raising OverflowError.
        ledger.finish(
            row_id,
            stage="done",
            ok=1,
            usable=1,
            reason="ok",
            asks=10**25,
            tokens_in=10**30,
            tokens_out=-(10**30),
            cost_micro=10**40,
        )
        conn = hand.db()
        try:
            row = conn.execute(
                "SELECT stage, ok, usable, asks, tokens_in, tokens_out, cost_micro FROM remake_studies WHERE id = ?",
                (row_id,),
            ).fetchone()
            self.assertEqual(
                (row["stage"], row["ok"], row["usable"], row["asks"], row["tokens_in"], row["tokens_out"], row["cost_micro"]),
                ("done", 1, 1, MAX_I64, MAX_I64, MIN_I64, MAX_I64),
            )
        finally:
            conn.close()

    def test_release_guards_bool_and_64bit_overflow_rowid(self) -> None:
        row_id = ledger.claim("tt-7300", "glm-5.3-flash", 3)
        self.assertEqual(row_id, 1)
        for bad_id in (True, False, 10**30, -(10**30)):
            with self.subTest(bad_id=bad_id):
                ledger.release(bad_id)  # type: ignore[arg-type]
        self.assertEqual(ledger.used_today(), 1)
        ledger.release(row_id)
        self.assertEqual(ledger.used_today(), 0)

    def test_claim_rejects_boolean_limit(self) -> None:
        for bad_limit in (True, False):
            with self.subTest(limit=bad_limit):
                with self.assertRaises(hand.HandError):
                    ledger.claim("tt-7300", "glm-5.3-flash", bad_limit)  # type: ignore[arg-type]

    def test_seen_any_handles_empty_and_non_string_entries_safely(self) -> None:
        self.assertEqual(ledger.seen_any([]), set())
        self.assertFalse((self.root / "state" / "hands.db").exists())
        ledger.mark_used("7300", "tiktok", "https://www.tiktok.com/@a/video/7300")
        self.assertEqual(ledger.seen_any(["7300", "missing", {"bad": 1}, None]), {"7300"})  # type: ignore[list-item]

    def test_record_use_requires_study_id_prefix_matching_source(self) -> None:
        base = {
            "video_id": "7300",
            "source": "tiktok",
            "url": "https://www.tiktok.com/@someone/video/7300",
        }
        for bad_study_id in ("yt-7300", "ig-7300"):
            with self.subTest(study_id=bad_study_id):
                with self.assertRaises(hand.HandError):
                    ledger.record_use({**base, "study_id": bad_study_id})
        got = ledger.record_use({**base, "study_id": "tt-7300"})
        self.assertEqual(got, {"marked": True})


if __name__ == "__main__":
    unittest.main()
