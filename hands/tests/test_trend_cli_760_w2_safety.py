"""Safety and boundary regression tests for hands/lib/teeny_hands/trend/cli.py."""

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

from teeny_hands import hand
from teeny_hands.trend import cli, digg, top as reads

UUID = "01234567-89ab-4cde-8f01-23456789abcd"


class TrendCliSafetyTest(unittest.TestCase):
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

    def test_bounded_supports_zero_lower_bound_and_rejects_non_canonical_or_huge_values(self) -> None:
        parse_leading = cli._bounded(0, 10, "--leading")
        self.assertEqual(parse_leading("0"), 0)
        self.assertEqual(parse_leading("10"), 10)

        for bad in ("-0", "-1", "11", "\u0664", "1_0", "+4", " 4", "4\n", "", "abc", "9" * 5000, None, False):
            with self.subTest(bad=repr(bad)[:40]):
                with self.assertRaises(argparse.ArgumentTypeError):
                    parse_leading(bad)  # type: ignore[arg-type]

    def test_slot_and_cluster_reject_trailing_newline_bypass(self) -> None:
        self.assertIsNone(cli._slot(None))
        self.assertEqual(cli._slot("2026-11-18:noon"), "2026-11-18:noon")
        self.assertEqual(cli._cluster(UUID), UUID)

        for bad_slot in ("2026-11-18:noon\n", "../x", "", "a" * 65, "-bad"):
            with self.subTest(slot=repr(bad_slot)):
                with self.assertRaises(hand.HandError):
                    cli._slot(bad_slot)

        for bad_cluster in (f"{UUID}\n", UUID.upper(), "not-a-uuid", ""):
            with self.subTest(cluster=repr(bad_cluster)):
                with self.assertRaises(digg.DiggError) as ctx:
                    cli._cluster(bad_cluster)
                self.assertEqual(ctx.exception.reason, "failed")

    def test_main_blocks_trailing_newlines_and_dispatches_valid_calls(self) -> None:
        with mock.patch.object(reads, "top", return_value={"stories": [], "cached": False}) as m_top, \
                mock.patch.object(reads, "story", return_value={"story": {"cluster": UUID}, "posts": []}) as m_story:
            code, payload = self._run_main(["top", "--slot", "2026-11-18:noon\n"])
            self.assertEqual((code, payload["ok"]), (1, False))
            m_top.assert_not_called()

            code, payload = self._run_main(["story", f"{UUID}\n"])
            self.assertEqual((code, payload["ok"], payload["reason"]), (1, False, "failed"))
            m_story.assert_not_called()

            code, payload = self._run_main(["top", "--slot", "2026-11-18:noon", "--leading", "0", "--limit", "5"])
            self.assertEqual((code, payload["ok"]), (0, True))
            m_top.assert_called_once_with("2026-11-18:noon", 5, 0, 3, False)

            code, payload = self._run_main(["story", UUID, "--max", "12"])
            self.assertEqual((code, payload["ok"]), (0, True))
            m_story.assert_called_once_with(UUID, 12)

    def test_main_rejects_lone_surrogates_and_malformed_argv_under_strict_utf8_stderr(self) -> None:
        for bad_argv in (["\udcff"], ["story", "\ud800"], ["top", "--limit", "\udc80"], [None], "top"):
            with self.subTest(argv=repr(bad_argv)):
                code, payload = self._run_main(bad_argv, strict_stderr=True)
                self.assertEqual(code, 1)
                self.assertEqual(payload, {"ok": False, "error": "bad arguments to hands/trend"})


if __name__ == "__main__":
    unittest.main()
