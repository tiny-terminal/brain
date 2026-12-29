"""Safety and boundary regression tests for hands/lib/teeny_hands/tinker/cli.py."""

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

from teeny_hands.tinker import cli, fever, jobs


class TinkerCliSafetyTest(unittest.TestCase):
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

    def test_bounded_enforces_canonical_ascii_and_rejects_huge_or_non_string_values(self) -> None:
        parse_max = cli._bounded(1, 100, "--max")
        self.assertEqual(parse_max("1"), 1)
        self.assertEqual(parse_max("100"), 100)

        for bad in ("\u0661\u0660", "1_0", "+10", " 10", "10\n", "0", "101", "-1", "", "abc", "9" * 5000, None, True):
            with self.subTest(bad=repr(bad)[:40]):
                with self.assertRaises(argparse.ArgumentTypeError):
                    parse_max(bad)  # type: ignore[arg-type]

        with self.assertRaises(argparse.ArgumentTypeError):
            cli._bounded(-5, 5, "offset")("-0")

    def test_main_dispatches_valid_verbs_and_rejects_non_ascii_status_max(self) -> None:
        with mock.patch.object(jobs, "status", return_value={"runs": []}) as m_status, \
                mock.patch.object(fever, "fever", return_value={"wrote": "FEVER.md"}) as m_fever:
            code, payload = self._run_main(["status", "--max", "25"])
            self.assertEqual((code, payload["ok"]), (0, True))
            m_status.assert_called_once_with(25)

            code, payload = self._run_main(("fever",))
            self.assertEqual((code, payload["ok"], payload["wrote"]), (0, True, "FEVER.md"))
            m_fever.assert_called_once_with()

            code, payload = self._run_main(["status", "--max", "\u0662\u0665"])
            self.assertEqual((code, payload["ok"], payload["error"]), (1, False, "bad arguments to hands/tinker"))
            self.assertEqual(m_status.call_count, 1)

    def test_main_rejects_lone_surrogates_and_malformed_argv_under_strict_utf8_stderr(self) -> None:
        for bad_argv in (["\udcff"], ["status", "--max", "\ud800"], [None], "run"):
            with self.subTest(argv=repr(bad_argv)):
                code, payload = self._run_main(bad_argv, strict_stderr=True)
                self.assertEqual(code, 1)
                self.assertEqual(payload, {"ok": False, "error": "bad arguments to hands/tinker"})


if __name__ == "__main__":
    unittest.main()
