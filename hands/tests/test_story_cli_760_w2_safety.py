"""Safety and boundary regression tests for hands/lib/teeny_hands/story/cli.py."""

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
from teeny_hands.story import audit, cli, desk, runs, store


class StoryCliSafetyTest(unittest.TestCase):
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

    def test_bounded_converts_5000_digit_ints_non_strings_and_minus_zero_to_argument_type_error(self) -> None:
        parse_hours = cli._bounded(1, 168, "--hours")
        self.assertEqual(parse_hours("1"), 1)
        self.assertEqual(parse_hours("168"), 168)

        for bad in ("9" * 5000, "0" * 5000 + "1", None, 24, True, "\u0662\u0664", "2_4", "+24", "24\n"):
            with self.subTest(bad=repr(bad)[:40]):
                with self.assertRaises(argparse.ArgumentTypeError):
                    parse_hours(bad)  # type: ignore[arg-type]

        parse_signed = cli._bounded(-10, 10, "offset")
        self.assertEqual(parse_signed("-10"), -10)
        self.assertEqual(parse_signed("0"), 0)
        with self.assertRaises(argparse.ArgumentTypeError):
            parse_signed("-0")

    def test_main_dispatches_valid_bounded_flags_and_preserves_surrogate_storyline_refusal(self) -> None:
        with mock.patch.object(store, "due", return_value={"due": []}) as m_due, \
                mock.patch.object(desk, "desk", return_value={"events": []}) as m_desk, \
                mock.patch.object(runs, "runs", return_value={"runs": []}) as m_runs:
            self.assertEqual(self._run_main(["due", "--days", "30"])[0], 0)
            self.assertEqual(self._run_main(("desk", "--hours", "168"))[0], 0)
            self.assertEqual(self._run_main(["runs", "--limit", "100", "--full"])[0], 0)
            m_due.assert_called_once_with(30)
            m_desk.assert_called_once_with(168)
            m_runs.assert_called_once_with(100, True)

            code, payload = self._run_main(["due", "--days", "9" * 5000])
            self.assertEqual((code, payload["ok"], payload["error"]), (1, False, "bad arguments to hands/story"))

        with mock.patch.object(
            audit, "audit", side_effect=hand.Refused("unknown storyline", storyline="\\udcff")
        ) as m_audit:
            code, payload = self._run_main(["audit", "--storyline", "\udcff"], strict_stderr=True)
            self.assertEqual((code, payload["refused"], payload["storyline"]), (2, "unknown storyline", "\\udcff"))
            m_audit.assert_called_once_with("\udcff")

    def test_main_catches_strict_utf8_stderr_surrogate_errors_and_non_string_argv(self) -> None:
        for bad_argv in (["\udcff"], ["runs", "\ud800"], [None], [123], "state"):
            with self.subTest(argv=repr(bad_argv)):
                code, payload = self._run_main(bad_argv, strict_stderr=True)
                self.assertEqual(code, 1)
                self.assertEqual(payload, {"ok": False, "error": "bad arguments to hands/story"})


if __name__ == "__main__":
    unittest.main()
