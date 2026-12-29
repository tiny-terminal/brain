"""Safety and boundary regression tests for hands/lib/teeny_hands/remake/cli.py."""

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
from teeny_hands.remake import charts, cli


class RemakeCliSafetyTest(unittest.TestCase):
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

    def test_bounded_accepts_canonical_ascii_and_rejects_non_canonical_or_huge_values(self) -> None:
        parse_max = cli._bounded(1, 50, "--max")
        self.assertEqual(parse_max("1"), 1)
        self.assertEqual(parse_max("15"), 15)
        self.assertEqual(parse_max("50"), 50)

        for bad in ("\u0661\u0665", "1_5", "+15", " 15", "15\n", "0", "51", "-1", "", "abc", "9" * 5000, None, True):
            with self.subTest(bad=repr(bad)):
                with self.assertRaises(argparse.ArgumentTypeError):
                    parse_max(bad)  # type: ignore[arg-type]

        with self.assertRaises(argparse.ArgumentTypeError):
            cli._bounded(-5, 5, "offset")("-0")

    def test_slot_rejects_trailing_newline_control_chars_and_traversal(self) -> None:
        self.assertIsNone(cli._slot(None))
        self.assertEqual(cli._slot("2026-11-18:morning"), "2026-11-18:morning")
        self.assertEqual(cli._slot("a" * 64), "a" * 64)

        for bad_slot in (
            "2026-11-18:morning\n",
            "2026-11-18:morning\r\n",
            "2026-11-18\x00morning",
            "../etc/passwd",
            "-leading-dash",
            "",
            "a" * 65,
        ):
            with self.subTest(slot=repr(bad_slot)):
                with self.assertRaises(hand.HandError):
                    cli._slot(bad_slot)

    def test_main_rejects_trailing_newline_slot_before_calling_charts_top(self) -> None:
        with mock.patch.object(charts, "top", return_value={"candidates": [], "cached": False}) as m_top:
            code, payload = self._run_main(["charts", "--slot", "2026-11-18:morning\n"])
            self.assertEqual(code, 1)
            self.assertFalse(payload["ok"])
            self.assertIn("--slot", payload["error"])
            m_top.assert_not_called()

            code, payload = self._run_main(["charts", "--slot", "2026-11-18:morning", "--max", "10", "--fresh"])
            self.assertEqual((code, payload["ok"]), (0, True))
            m_top.assert_called_once_with("2026-11-18:morning", 10, fresh=True)

    def test_main_rejects_lone_surrogates_and_malformed_argv_under_strict_utf8_stderr(self) -> None:
        for bad_argv in (["\udcff"], ["charts", "--slot", "slot-\ud800"], ["charts", "--max", "\udc80"], [123], None):
            with self.subTest(argv=repr(bad_argv)):
                code, payload = self._run_main(bad_argv, strict_stderr=True)
                self.assertEqual(code, 1)
                self.assertEqual(payload, {"ok": False, "error": "bad arguments to hands/remake"})


if __name__ == "__main__":
    unittest.main()
