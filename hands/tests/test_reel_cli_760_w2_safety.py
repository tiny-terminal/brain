"""Safety and boundary regression tests for hands/lib/teeny_hands/reel/cli.py."""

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

from teeny_hands.reel import cli, reels


class ReelCliSafetyTest(unittest.TestCase):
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

    def test_bounded_accepts_canonical_ascii_boundaries(self) -> None:
        parse_max = cli._bounded(1, 100, "--max")
        self.assertEqual(parse_max("1"), 1)
        self.assertEqual(parse_max("20"), 20)
        self.assertEqual(parse_max("100"), 100)

        parse_id = cli._bounded(1, 2**62, "ID")
        self.assertEqual(parse_id("1"), 1)
        self.assertEqual(parse_id(str(2**62)), 2**62)

        parse_signed = cli._bounded(-5, 5, "offset")
        self.assertEqual(parse_signed("-5"), -5)
        self.assertEqual(parse_signed("0"), 0)
        self.assertEqual(parse_signed("5"), 5)

    def test_bounded_rejects_non_ascii_underscores_signs_whitespace_and_huge_ints(self) -> None:
        parse_max = cli._bounded(1, 100, "--max")
        bad_inputs: tuple[object, ...] = (
            "\u0662\u0660",  # Arabic-Indic 20
            "\uff12\uff10",  # Fullwidth 20
            "2_0",
            "+20",
            " 20",
            "20 ",
            "20\n",
            "0",
            "101",
            "-1",
            "",
            "abc",
            "9" * 5000,  # exceeds Python 3.11 int string conversion limit
            "0" * 5000 + "5",
            None,
            20,
            True,
        )
        for bad in bad_inputs:
            with self.subTest(bad=repr(bad)):
                with self.assertRaises(argparse.ArgumentTypeError):
                    parse_max(bad)  # type: ignore[arg-type]

        parse_signed = cli._bounded(-5, 5, "offset")
        with self.assertRaises(argparse.ArgumentTypeError):
            parse_signed("-0")

    def test_main_dispatches_valid_list_and_get_and_rejects_non_ascii_digits(self) -> None:
        with mock.patch.object(reels, "listing", return_value={"assets": [], "spent_today_usd": 0.0}) as m_list:
            code, payload = self._run_main(["list", "--max", "25"])
            self.assertEqual((code, payload["ok"]), (0, True))
            m_list.assert_called_once_with(25)

            code, payload = self._run_main(("list", "--max", "\u0662\u0665"))
            self.assertEqual((code, payload["ok"], payload["error"]), (1, False, "bad arguments to hands/reel"))
            self.assertEqual(m_list.call_count, 1)

        with mock.patch.object(reels, "get", return_value={"asset": {"id": 7}}) as m_get:
            code, payload = self._run_main(["get", "7"])
            self.assertEqual((code, payload["ok"], payload["asset"]), (0, True, {"id": 7}))
            m_get.assert_called_once_with(7)

            code, payload = self._run_main(["get", "1_0"])
            self.assertEqual((code, payload["ok"]), (1, False))
            self.assertEqual(m_get.call_count, 1)

    def test_main_rejects_lone_surrogates_and_malformed_argv_cleanly_under_strict_utf8_stderr(self) -> None:
        for bad_argv in (["\udcff"], ["get", "\ud800"], ["list", "--max", "\udc80"], [None], "list"):
            with self.subTest(argv=repr(bad_argv)):
                code, payload = self._run_main(bad_argv, strict_stderr=True)
                self.assertEqual(code, 1)
                self.assertEqual(payload, {"ok": False, "error": "bad arguments to hands/reel"})


if __name__ == "__main__":
    unittest.main()
