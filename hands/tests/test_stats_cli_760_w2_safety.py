"""Safety and boundary regression tests for hands/lib/teeny_hands/stats/cli.py."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from teeny_hands.stats import board, cli, collect


class StatsCliSafetyTest(unittest.TestCase):
    def _run_main(self, argv: object, strict_stderr: bool = False) -> tuple[int, dict]:
        out = io.StringIO()
        raw_err = io.BytesIO()
        err = io.TextIOWrapper(raw_err, encoding="utf-8", errors="strict") if strict_stderr else io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(argv)  # type: ignore[arg-type]
        if strict_stderr:
            err.flush()
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 1, f"expected one JSON line, got {out.getvalue()!r}")
        return code, json.loads(lines[0])

    def test_days_and_board_days_enforce_canonical_ascii_bounds(self) -> None:
        self.assertEqual(cli._days("1"), 1)
        self.assertEqual(cli._days("365"), 365)
        self.assertEqual(cli._board_days("1"), 1)
        self.assertEqual(cli._board_days("30"), 30)

        for fn, high in ((cli._days, 365), (cli._board_days, 30)):
            for bad in ("\u0667", "1_0", "+7", " 7", "7\n", "0", str(high + 1), "-1", "", "abc", "9" * 5000, None):
                with self.subTest(fn=fn.__name__, bad=repr(bad)):
                    with self.assertRaises(argparse.ArgumentTypeError):
                        fn(bad)  # type: ignore[arg-type]

    def test_metric_rejects_leading_dot_bypass_multi_dot_control_chars_and_blank(self) -> None:
        self.assertEqual(cli._metric("karma"), "karma")
        self.assertEqual(cli._metric("x.followers"), "x.followers")
        self.assertEqual(cli._metric("moltbook_ledger.live_posts_24h"), "moltbook_ledger.live_posts_24h")

        for bad in (
            ".karma",  # collect.get(".karma") previously matched unqualified "karma" via partition(".")
            "x.",
            "x..followers",
            "x.followers.extra",
            "x.followers\n",
            "x.followers\x00",
            " x.followers",
            "",
            "a" * 65,
            None,
        ):
            with self.subTest(metric=repr(bad)):
                with self.assertRaises(argparse.ArgumentTypeError):
                    cli._metric(bad)  # type: ignore[arg-type]

    def test_main_blocks_malformed_metrics_and_non_ascii_days_before_db_access(self) -> None:
        with mock.patch.object(collect, "get", return_value={"source": "moltbook", "metric": "karma", "value": 42}) as m_get:
            code, payload = self._run_main(["get", ".karma"])
            self.assertEqual((code, payload["ok"]), (1, False))
            m_get.assert_not_called()

            code, payload = self._run_main(["get", "moltbook.karma"])
            self.assertEqual((code, payload["ok"], payload["value"]), (0, True, 42))
            m_get.assert_called_once_with("moltbook.karma")

        with mock.patch.object(collect, "report", return_value={"days": 14, "metrics": []}) as m_rep, \
                mock.patch.object(board, "board", return_value={"days": 14}) as m_board:
            self.assertEqual(self._run_main(["report", "--days", "\u0661\u0664"])[0], 1)
            self.assertEqual(self._run_main(["board", "--days", "1_4"])[0], 1)
            m_rep.assert_not_called()
            m_board.assert_not_called()

            self.assertEqual(self._run_main(["report", "--days", "14"])[0], 0)
            self.assertEqual(self._run_main(["board", "--days", "14"])[0], 0)
            m_rep.assert_called_once_with(14)
            m_board.assert_called_once_with(14)

    def test_main_rejects_lone_surrogates_and_malformed_argv_under_strict_utf8_stderr(self) -> None:
        for bad_argv in (["\udcff"], ["get", "x.\ud800"], ["report", "--days", "\udc80"], [None], "snapshot"):
            with self.subTest(argv=repr(bad_argv)):
                code, payload = self._run_main(bad_argv, strict_stderr=True)
                self.assertEqual(code, 1)
                self.assertEqual(payload, {"ok": False, "error": "bad arguments to hands/stats"})


if __name__ == "__main__":
    unittest.main()
