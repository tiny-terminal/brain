"""Safety tests for hands/lib/teeny_hands/stats/collect.py."""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
LIB = HERE.parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands import hand  # noqa: E402
from teeny_hands.stats import collect  # noqa: E402

T0 = 1_789_369_200.0


class StatsCollectSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("", encoding="utf-8")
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

    def test_number_rejects_nan_infinity_and_booleans(self) -> None:
        for bad in (True, False, float("nan"), float("inf"), float("-inf"), "12", None):
            self.assertIsNone(collect._number(bad))  # noqa: SLF001
        self.assertEqual(collect._number(42), 42.0)  # noqa: SLF001

    def test_reddit_sqlite_or_corrupt_value_is_isolated_in_snapshot_failed(self) -> None:
        with mock.patch("teeny_hands.reddit.rules.db", side_effect=sqlite3.OperationalError("database is corrupt")):
            out = collect.snapshot()
        self.assertIn("reddit", out.get("failed", {}))

        from teeny_hands.reddit import rules
        conn = rules.db()
        try:
            conn.execute(
                "INSERT INTO reddit_account (handle, karma_post, karma_comment, age_days, checked_at)"
                " VALUES ('teeny', 'not-a-number', 5, 1, ?)",
                (T0,),
            )
        finally:
            conn.close()
        out2 = collect.snapshot()
        self.assertIn("reddit", out2.get("failed", {}))

    def test_github_metrics_ignores_boolean_or_malformed_stargazers_count(self) -> None:
        class FakeGH:
            def call(self, method, path, params=None):
                if path == "/users/teeny":
                    return {"followers": float("nan"), "public_repos": 2}
                return [
                    {"stargazers_count": 10, "fork": False},
                    {"stargazers_count": True, "fork": False},
                    {"stargazers_count": "bad", "fork": False},
                    {"stargazers_count": -5, "fork": False},
                ]

        with mock.patch("teeny_hands.gh.client.GitHubApi.from_settings", return_value=FakeGH()), \
             mock.patch("teeny_hands.gh.client.user", return_value="teeny"):
            got = collect.github_metrics()
        self.assertEqual(got, {"public_repos": 2.0, "stars": 10.0})

    def test_report_rejects_invalid_days_and_skips_corrupt_dates(self) -> None:
        for bad in (True, False, -1, 1_000_000, 10**9):
            with self.subTest(bad=bad), self.assertRaises(hand.HandError):
                collect.report(bad)  # type: ignore[arg-type]

        conn = collect.db()
        try:
            conn.execute("INSERT INTO stats (date, source, metric, value, at) VALUES ('not-a-date', 'x', 'followers', 10, ?)", (T0,))
            conn.execute("INSERT INTO stats (date, source, metric, value, at) VALUES ('2026-09-14', 'github', 'stars', 7, ?)", (T0,))
        finally:
            conn.close()
        got = collect.report(7)
        self.assertEqual([m["source"] for m in got["metrics"]], ["github"])

        conn = collect.db()
        try:
            conn.execute("INSERT INTO stats (date, source, metric, value, at) VALUES ('2026-09-07', 'github', 'stars', 5, ?)", (T0,))
            conn.execute("INSERT INTO stats (date, source, metric, value, at) VALUES ('2026-09-07', 'moltbook', 'karma', -1e308, ?)", (T0,))
            conn.execute("INSERT INTO stats (date, source, metric, value, at) VALUES ('2026-09-14', 'moltbook', 'karma', 1e308, ?)", (T0,))
        finally:
            conn.close()
        got_overflow = collect.report(7)
        by_source = {m["source"]: m for m in got_overflow["metrics"]}
        self.assertEqual(by_source["github"]["delta"], 2)
        self.assertIn("value", by_source["moltbook"])
        self.assertNotIn("delta", by_source["moltbook"])
        self.assertNotIn("was", by_source["moltbook"])


if __name__ == "__main__":
    unittest.main()
