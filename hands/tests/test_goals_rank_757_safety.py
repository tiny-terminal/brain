"""Safety regression tests for teeny_hands.goals.rank (#757)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.goals import ledger, rank  # noqa: E402

T0 = 1_789_369_200.0
DAY = 86400.0


def _goal(
    gid: int,
    status: str = "solved",
    *,
    family: str = "f",
    component: str = "attention",
    channel: str = "x",
    check_kind: str = "stats_delta",
    params: dict | None = None,
    instruction: str | None = None,
    p_hat: object = 0.5,
    first: bool = False,
    novel: bool = True,
    include_resolved: bool = True,
    resolved_at: object = T0,
    deadline_at: object = T0 + DAY,
) -> dict:
    out = {
        "id": gid,
        "family": family,
        "status": status,
        "component": component,
        "channel": channel,
        "first": first,
        "novel": novel,
        "instruction": instruction or f"unique goal instruction number {gid}",
        "check_kind": check_kind,
        "params": params if params is not None else {"source": "x", "metric": f"m{gid}", "at_least": 10},
        "p_hat": p_hat,
    }
    if include_resolved:
        out["resolved_at"] = resolved_at
    if deadline_at is not None:
        out["deadline_at"] = deadline_at
    return out


class GoalsRankSafetyTest(unittest.TestCase):
    def test_same_check_and_same_target_guard_zero_negative_nan_and_overflow_thresholds(self) -> None:
        base = {"source": "x", "metric": "followers"}
        zero_a = _goal(1, params={**base, "at_least": 0})
        zero_b = _goal(2, params={**base, "at_least": 0})
        pos = _goal(3, params={**base, "at_least": 10})
        neg = _goal(4, params={**base, "at_least": -5})
        pos5 = _goal(5, params={**base, "at_least": 5})
        huge = _goal(6, params={**base, "at_least": 10**400})
        nan_g = _goal(7, params={**base, "at_least": float("nan")})

        with self.subTest("zero_vs_zero"):
            self.assertIs(rank.same_check(zero_a, zero_b), True)
            self.assertIs(rank.same_target(zero_a, zero_b), True)
        with self.subTest("zero_vs_positive"):
            self.assertIs(rank.same_check(zero_a, pos), False)
            self.assertIs(rank.same_target(zero_a, pos), False)
        with self.subTest("negative_vs_positive"):
            self.assertIs(rank.same_check(neg, pos5), False)
            self.assertIs(rank.same_target(neg, pos5), False)
        with self.subTest("overflow_threshold"):
            self.assertIs(rank.same_check(huge, pos), False)
            self.assertIs(rank.same_target(huge, pos), False)
        with self.subTest("nan_threshold"):
            self.assertIs(rank.same_check(nan_g, nan_g), False)
            self.assertIs(rank.same_target(nan_g, nan_g), False)

    def test_annecs_handles_missing_or_null_resolved_at_without_crashing(self) -> None:
        goals = [
            _goal(1, "solved", include_resolved=False, instruction="build alpha cli utility"),
            _goal(2, "solved", resolved_at=T0 - DAY, instruction="publish beta rust crate"),
            _goal(3, "solved", resolved_at=None, instruction="ship gamma browser plugin"),
        ]
        out = rank.annecs(goals, ledger.CHANNELS)
        self.assertEqual(out["solved"], 3)
        self.assertEqual(out["annecs"], 3)
        self.assertEqual(out["counted"], [2, 1, 3])

    def test_quality_clamps_out_of_range_and_non_finite_p_hat_so_nan_never_poisons_niche(self) -> None:
        nan_goal = _goal(1, "solved", resolved_at=T0 - DAY, p_hat=float("nan"), instruction="first niche solve alpha")
        better_goal = _goal(2, "solved", resolved_at=T0, p_hat=0.2, instruction="second harder solve beta")
        with self.subTest("nan_fallback"):
            self.assertEqual(rank.quality(nan_goal), 1.5)
        with self.subTest("bool_fallback"):
            self.assertEqual(rank.quality(_goal(3, p_hat=True)), 1.5)
        with self.subTest("clamp_low"):
            self.assertEqual(rank.quality(_goal(4, p_hat=-0.5)), 3.0)
        with self.subTest("clamp_high"):
            self.assertEqual(rank.quality(_goal(5, p_hat=1.5)), 0.0)
        with self.subTest("niche_not_poisoned_by_nan"):
            niche = rank.annecs([nan_goal, better_goal], ledger.CHANNELS)["archive"]["niches"][0]
            self.assertEqual(niche["best"]["id"], 2)
            self.assertEqual(niche["best"]["quality"], 2.4)

    def test_family_stats_preserves_epoch_zero_and_skips_future_or_nan_resolved_at(self) -> None:
        now = 100 * DAY
        goals = [
            _goal(1, "solved", family="epoch", resolved_at=0.0),
            _goal(2, "failed", family="epoch", resolved_at=now - 20 * DAY),
            _goal(3, "solved", family="future", resolved_at=now + 5 * DAY),
            _goal(4, "failed", family="future", resolved_at=now - 20 * DAY),
        ]
        stats = rank.family_stats(goals, now)
        # For "epoch": goal 1 was at 0.0 (100d ago -> neither recent nor older), goal 2 was 20d ago (older: 0/1).
        # recent rate = (0+1)/(0+2) = 0.5; older rate = (0+1)/(1+2) = 1/3; |0.5 - 1/3| = 0.1667.
        self.assertEqual(stats["epoch"]["lp"], round(abs(0.5 - (1 / 3)), 4))
        # For "future": goal 3 has future timestamp (not in recent!), goal 4 in older (0/1).
        self.assertEqual(stats["future"]["lp"], round(abs(0.5 - (1 / 3)), 4))


if __name__ == "__main__":
    unittest.main()
