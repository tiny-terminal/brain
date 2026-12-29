"""Safety regression tests for hands/lib/teeny_hands/gh/cli.py."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import unittest
from unittest import mock

from teeny_hands.gh import cli, reads


class GhCli761SafetyTest(unittest.TestCase):
    def _run_main(self, argv: object, strict_stderr: bool = False) -> tuple[int, dict]:
        out = io.StringIO()
        raw_err = io.BytesIO()
        err = io.TextIOWrapper(raw_err, encoding="utf-8", errors="strict") if strict_stderr else io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(argv)  # type: ignore[arg-type]
        if strict_stderr:
            err.flush()
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        return code, json.loads(lines[0])

    def test_bounded_rejects_leading_zeros_non_ascii_and_over_4300_digits(self) -> None:
        parse_num = cli._bounded(1, 10**9, "NUMBER")
        self.assertEqual(parse_num("1"), 1)
        self.assertEqual(parse_num("1000000000"), 10**9)
        for bad in ("0", "01", "0042", "+42", " 42", "42\n", "4_2", "\u0664\u0662", str(10**9 + 1), "9" * 5000, None):
            with self.subTest(bad=repr(bad)[:30]):
                with self.assertRaisesRegex(argparse.ArgumentTypeError, r"^NUMBER is 1\.\.1000000000$"):
                    parse_num(bad)  # type: ignore[arg-type]

        signed = cli._bounded(-5, 5, "--offset")
        self.assertEqual(signed("0"), 0)
        self.assertEqual(signed("-5"), -5)
        for bad_signed in ("-0", "00", "-02", "02"):
            with self.assertRaises(argparse.ArgumentTypeError):
                signed(bad_signed)

    def test_issues_validates_printable_unicode_labels_and_rejects_blank_or_control_labels(self) -> None:
        with mock.patch.object(reads, "issues", return_value={"issues": []}) as m_issues:
            code, payload = self._run_main(["issues", "tiny-terminal/brain", "--label", "  über-bug  ", "--max", "25"])
            self.assertEqual((code, payload["ok"]), (0, True))
            m_issues.assert_called_once_with("tiny-terminal/brain", "über-bug", 25)

            for bad_label in ("", "   ", "\u200b", "bug\nnext", "bug\x00", "bug\u2028line", "x" * 101):
                code, payload = self._run_main(["issues", "tiny-terminal/brain", "--label", bad_label])
                self.assertEqual((code, payload["ok"], payload["error"]), (1, False, "bad arguments to hands/gh"))
            self.assertEqual(m_issues.call_count, 1)

    def test_main_rejects_surrogate_or_non_sequence_argv_under_strict_utf8_stderr(self) -> None:
        for bad_argv in (["\ud800"], ["pr", "tiny-terminal/brain", "\udcff"], [None], "whoami"):
            with self.subTest(argv=repr(bad_argv)):
                code, payload = self._run_main(bad_argv, strict_stderr=True)
                self.assertEqual((code, payload), (1, {"ok": False, "error": "bad arguments to hands/gh"}))


if __name__ == "__main__":
    unittest.main()
