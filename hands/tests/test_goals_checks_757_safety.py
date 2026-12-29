"""Safety regression tests for teeny_hands.goals.checks (#757)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands import hand  # noqa: E402
from teeny_hands.goals import checks  # noqa: E402

T0 = 1_789_369_200.0  # 2026-09-14T07:00:00Z


class GoalsChecksSafetyTest(unittest.TestCase):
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

    def test_finite_and_amount_reject_overflowing_integers_without_crashing(self) -> None:
        for huge in (10**400, -(10**400)):
            with self.subTest(huge=huge):
                self.assertIs(checks._finite(huge), False)
        bad_checks = [
            {"kind": "stats_delta", "params": {"source": "x", "metric": "followers", "at_least": 10**400}},
            {"kind": "wallet_inflow", "params": {"at_least_usdc": 10**400}},
            {"kind": "world_delta", "params": {"component": "attention", "at_least": -(10**400)}},
            {"kind": "stimuli_count", "params": {"kind": "mention", "at_least": 10**400}},
        ]
        for spec in bad_checks:
            with self.subTest(kind=spec["kind"]):
                with self.assertRaises(checks.BadParams):
                    checks.validate(spec)

    def test_patterns_reject_trailing_newlines_and_dot_repo_segments(self) -> None:
        bad_specs = [
            {"kind": "stats_delta", "params": {"source": "x", "metric": "followers\n", "at_least": 1}},
            {"kind": "stimuli_count", "params": {"kind": "mention\n", "at_least": 1}},
            {"kind": "pr_merged", "params": {"repo": "owner/repo\n"}},
            {"kind": "pr_merged", "params": {"repo": "owner/."}},
            {"kind": "pr_merged", "params": {"repo": "owner/.."}},
            {"kind": "pr_merged", "params": {"repo": "owner/repo", "author": "alice\n"}},
        ]
        for spec in bad_specs:
            with self.subTest(spec=spec):
                with self.assertRaises(checks.BadParams):
                    checks.validate(spec)

    def test_stats_value_and_eval_reject_null_and_non_finite_rows(self) -> None:
        conn = hand.db()
        try:
            with hand.transaction(conn):
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS stats (date TEXT, source TEXT, metric TEXT, value REAL, at REAL)"
                )
                conn.execute(
                    "INSERT INTO stats (date, source, metric, value, at) VALUES (?,?,?,?,?)",
                    ("2026-09-14", "x", "null_m", None, T0),
                )
                conn.execute(
                    "INSERT INTO stats (date, source, metric, value, at) VALUES (?,?,?,?,?)",
                    ("2026-09-14", "x", "inf_m", float("inf"), T0),
                )
                conn.execute(
                    "INSERT INTO stats (date, source, metric, value, at) VALUES (?,?,?,?,?)",
                    ("2026-09-14", "x", "text_m", "not-a-number", T0),
                )
        finally:
            conn.close()

        for metric in ("null_m", "inf_m", "text_m"):
            with self.subTest(metric=metric):
                with self.assertRaises(checks.Unavailable):
                    checks.stats_value("x", metric, None)
                goal = {
                    "check_kind": "stats_delta",
                    "proposed_at": T0,
                    "params": {"source": "x", "metric": metric, "at_least": 1.0},
                }
                with self.assertRaises(checks.Unavailable):
                    checks.evaluate(goal, 10.0)

    def test_merged_prs_and_pr_eval_handle_malformed_payloads_and_naive_iso_utc(self) -> None:
        fake_api = mock.Mock()
        for payload in (None, [], "bad", {"items": 123}, {"items": "bad"}):
            with self.subTest(payload=payload):
                fake_api.search_issues.return_value = payload
                with mock.patch("teeny_hands.gh.client.GitHubApi.from_settings", return_value=fake_api):
                    self.assertEqual(checks.merged_prs("owner/repo", "alice", T0), [])

        self.assertEqual(checks._ts("2026-09-14T07:00:00"), T0)

        goal = {
            "check_kind": "pr_merged",
            "proposed_at": T0,
            "deadline_at": T0 + 3600,
            "params": {"repo": "owner/repo", "author": "alice"},
        }
        mixed = [
            None,
            "str",
            {"repo": "owner/repo", "merged_at": "2026-09-14T07:05:00", "number": 42},
        ]
        with mock.patch.object(checks, "merged_prs", return_value=mixed):
            res = checks.evaluate(goal, None)
        self.assertIs(res["passed"], True)
        self.assertEqual(res["evidence"]["merged"], [42])

    def test_wallet_baseline_and_eval_guard_bool_overflow_zero_baseline_at_and_bad_base(self) -> None:
        goal = {
            "check_kind": "wallet_inflow",
            "proposed_at": 1000.0,
            "baseline_at": 0.0,
            "params": {"at_least_usdc": 1.0},
        }
        for bad_balance in (True, False, 10**400, -1):
            with self.subTest(bad_balance=bad_balance):
                with mock.patch.object(checks, "usdc_balance", return_value=bad_balance):
                    with self.assertRaises(checks.Unavailable):
                        checks.baseline(goal)

        with mock.patch.object(checks, "usdc_balance", return_value=2_000_000), \
                mock.patch.object(checks, "usdc_paid_out", return_value=0) as paid_mock:
            res = checks.evaluate(goal, 1_000_000.0)
        paid_mock.assert_called_once_with(0.0)
        self.assertIs(res["passed"], True)
        self.assertEqual(res["evidence"]["inflow_usdc"], 1.0)

        for bad_base in (None, float("nan"), float("inf"), True):
            with self.subTest(bad_base=bad_base):
                with mock.patch.object(checks, "usdc_balance", return_value=2_000_000), \
                        mock.patch.object(checks, "usdc_paid_out", return_value=0):
                    with self.assertRaises(checks.Unavailable):
                        checks.evaluate(goal, bad_base)


if __name__ == "__main__":
    unittest.main()
