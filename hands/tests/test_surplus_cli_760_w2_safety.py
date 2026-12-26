"""Safety and boundary regression tests for hands/lib/teeny_hands/surplus/cli.py."""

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

from teeny_hands.surplus import cli, sweep


class SurplusCliSafetyTest(unittest.TestCase):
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
        parse_max = cli._bounded(1, 500, "--max")
        self.assertEqual(parse_max("1"), 1)
        self.assertEqual(parse_max("20"), 20)
        self.assertEqual(parse_max("500"), 500)

        for bad in ("020", "01", "001", "\u0662\u0660", "\uff12\uff10", "2_0", "+20", " 20", "20\n", "0", "501", "-1", "", "abc", "9" * 5000, None, True):
            with self.subTest(bad=repr(bad)[:40]):
                with self.assertRaises(argparse.ArgumentTypeError):
                    parse_max(bad)  # type: ignore[arg-type]

        signed = cli._bounded(-5, 5, "offset")
        self.assertEqual(signed("0"), 0)
        self.assertEqual(signed("-5"), -5)
        for bad_signed in ("-0", "00", "05", "-05"):
            with self.subTest(bad_signed=bad_signed), self.assertRaises(argparse.ArgumentTypeError):
                signed(bad_signed)

    def test_main_dispatches_valid_verbs_and_rejects_non_ascii_max(self) -> None:
        with mock.patch.object(sweep, "runs", return_value=[{"id": 1}]) as m_runs, \
                mock.patch.object(sweep, "status", return_value={"on": False}) as m_status:
            code, payload = self._run_main(["log", "--max", "500"])
            self.assertEqual((code, payload["ok"], payload["runs"]), (0, True, [{"id": 1}]))
            m_runs.assert_called_once_with(500)

            code, payload = self._run_main(("status",))
            self.assertEqual((code, payload["ok"], payload["on"]), (0, True, False))
            m_status.assert_called_once_with()

            for bad_max in ("\u0662\u0660", "020"):
                code, payload = self._run_main(["log", "--max", bad_max])
                self.assertEqual((code, payload["ok"], payload["error"]), (1, False, "bad arguments to hands/surplus"))
            self.assertEqual(m_runs.call_count, 1)

    def test_main_rejects_lone_surrogates_and_malformed_argv_under_strict_utf8_stderr(self) -> None:
        for bad_argv in (["\udcff"], ["log", "--max", "\ud800"], [None], [123], "status"):
            with self.subTest(argv=repr(bad_argv)):
                code, payload = self._run_main(bad_argv, strict_stderr=True)
                self.assertEqual(code, 1)
                self.assertEqual(payload, {"ok": False, "error": "bad arguments to hands/surplus"})


if __name__ == "__main__":
    unittest.main()
