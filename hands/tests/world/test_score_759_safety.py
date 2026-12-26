"""Safety tests for teeny_hands.world.score: NaN/Inf cap bypass, bool rejection, negative penalties, and single-row validation."""

from __future__ import annotations

import unittest

from teeny_hands.world import score


class WorldScoreSafety759Test(unittest.TestCase):
    def test_curve_rejects_booleans_nonfinite_and_nonpositive_offset(self) -> None:
        for val, off in ((True, 10.0), (10.0, False), (float("nan"), 10.0), (float("inf"), 10.0), (5.0, 0.0), (5.0, -1.0)):
            with self.assertRaises(ValueError, msg=repr((val, off))):
                score.curve(val, off)  # type: ignore[arg-type]

    def test_credit_rejects_nan_that_would_bypass_daily_cap_and_bad_single_row(self) -> None:
        comp = score.BY_NAME["attention"]
        for bad_series in (
            [("2026-09-07", 100.0), ("2026-09-08", float("nan"))],
            [("2026-09-07", 100.0), ("2026-09-08", float("inf"))],
            [("2026-09-07", True), ("2026-09-08", 100.0)],
            [("2026-09-07", 100.0, True), ("2026-09-08", 110.0, 1)],
            [("not-a-date", 100.0)],
        ):
            with self.assertRaises(ValueError, msg=repr(bad_series)):
                score.credit(bad_series, comp)

    def test_credit_treats_none_version_as_v1(self) -> None:
        comp = score.BY_NAME["world"]
        got = score.credit([("2026-09-07", 2.0, None), ("2026-09-08", 3.0, 1)], comp)
        self.assertEqual(got["rebased"], 0)
        self.assertGreater(got["credit"], 0.0)

    def test_j_score_rejects_negative_or_boolean_penalties_and_nonfinite_credits(self) -> None:
        with self.assertRaises(ValueError):
            score.j_score({"attention": 0.1}, -1)
        with self.assertRaises(ValueError):
            score.j_score({"attention": 0.1}, True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            score.j_score({"attention": float("nan")}, 0)


if __name__ == "__main__":
    unittest.main()
