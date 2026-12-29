"""Safety regression tests for teeny_hands.guard.repeats."""

from __future__ import annotations

import os
from unittest import mock

from . import support
from teeny_hands import hand
from teeny_hands.guard import repeats


class RepeatsSafetyTest(support.Scratch):
    def _rows(self) -> list[tuple[str, float, str | None]]:
        conn = hand.open_db(repeats.SCHEMA)
        try:
            return [
                (r["surface"], float(r["score"]), r["similar_to"])
                for r in conn.execute("SELECT surface, score, similar_to FROM guard_repeats ORDER BY id").fetchall()
            ]
        finally:
            conn.close()

    def test_record_ignores_bool_and_non_finite_scores_and_clamps_huge_integers_without_overflow(self) -> None:
        for bad in (True, False, float("nan"), float("inf"), float("-inf"), "0.9", None):
            repeats.record("x", bad, "1")  # type: ignore[arg-type]
        self.assertEqual(self._rows(), [])

        repeats.record("x", 10**400, "high")
        repeats.record("x", -(10**400), "low")
        repeats.record("x", 0.85, "mid")
        self.assertEqual(self._rows(), [("x", 1.0, "high"), ("x", 0.0, "low"), ("x", 0.85, "mid")])

    def test_record_is_best_effort_on_os_error_and_store_error(self) -> None:
        with mock.patch.object(hand, "open_db", side_effect=hand.StoreError("store locked")):
            repeats.record("x", 0.9, "10")
        with mock.patch.object(hand, "open_db", side_effect=OSError("read-only filesystem")):
            repeats.record("x", 0.9, "11")

    def test_count_rejects_invalid_days_and_handles_huge_windows_without_overflow(self) -> None:
        os.environ["TEENY_NOW"] = "1764000000"
        repeats.record("x", 0.9, "101")
        for bad in (True, False, 0, -5, 1.5, "30"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    repeats.count(bad)  # type: ignore[arg-type]

        huge = repeats.count(10**400)
        self.assertEqual((huge["repeats"], huge["by_surface"]), (1, {"x": 1}))

    def test_closest_rejects_invalid_threshold_and_skips_malformed_earlier_items(self) -> None:
        earlier = [("a", "building open source robots today"), ("b", "shipping tiny terminal now")]
        for bad in (True, False, float("nan"), float("inf"), -0.1, 1.1, 10**400):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    repeats.closest("building open source robots today", earlier, threshold=bad)  # type: ignore[arg-type]

        mixed = [None, ("only_one",), ("ok", "building open source robots today")]
        self.assertEqual(
            repeats.closest("building open source robots today", mixed),  # type: ignore[arg-type]
            ("ok", 1.0),
        )
