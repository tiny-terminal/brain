"""Safety regression tests for hands/lib/teeny_hands/chan/cli.py."""
from __future__ import annotations

import argparse
import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout

from chan.support import Scratch, op
from teeny_hands.chan import cli


class ChanCli760SafetyTest(Scratch):
    def run_cli(self, *argv: str) -> tuple[int, dict]:
        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(list(argv))
        return code, json.loads(out.getvalue().strip().splitlines()[-1])

    def test_bounded_handles_over_4300_digits_and_negative_zero_with_argument_type_error(self) -> None:
        pos = cli._bounded(1, 50, "--max")
        for bad in ("1" * 5000, "0" * 5000 + "99", "-0"):
            with self.assertRaisesRegex(argparse.ArgumentTypeError, r"^--max is 1\.\.50$", msg=repr(bad[:20])):
                pos(bad)
        self.assertEqual(pos("15"), 15)

        signed = cli._bounded(-10, 10, "--offset")
        with self.assertRaisesRegex(argparse.ArgumentTypeError, r"^--offset is -10\.\.10$"):
            signed("-0")
        with self.assertRaisesRegex(argparse.ArgumentTypeError, r"^--offset is -10\.\.10$"):
            signed("-" + "9" * 5000)
        self.assertEqual(signed("-5"), -5)
        self.assertEqual(signed("0"), 0)

    def test_sparks_rejects_empty_boards_and_empty_segments(self) -> None:
        self.catalog("x", op(1))
        for bad in ("", "   ", ",", "x,", ",x", "x,,lit", "x\x00", "x\ud800"):
            code, got = self.run_cli("sparks", "--boards", bad)
            self.assertEqual(code, 1, repr(bad))
            self.assertEqual(got, {"ok": False, "error": "bad arguments to hands/chan"})

        code, got = self.run_cli("sparks", "--boards", "x, /x/", "--max", "1", "--seed", "run-1")
        self.assertEqual(code, 0)
        self.assertEqual(got["boards"], ["x"])
        self.assertEqual(got["seed"], "run-1")

    def test_sparks_rejects_control_chars_lone_surrogates_and_overlong_seed(self) -> None:
        self.catalog("x", op(1))
        for bad in ("", "   ", "a\u2028b", "a\u2029b", "\u200b", "seed\u200b1", "seed\x001", "seed\x1b[31m", "seed\x7f", "seed\x85", "seed\ud800", "s" * 129):
            code, got = self.run_cli("sparks", "--boards", "x", "--seed", bad)
            self.assertEqual(code, 1, repr(bad))
            self.assertEqual(got, {"ok": False, "error": "bad arguments to hands/chan"})

        code, got = self.run_cli("sparks", "--boards", "x", "--seed", "s" * 128)
        self.assertEqual(code, 0)
        self.assertEqual(got["seed"], "s" * 128)


if __name__ == "__main__":
    unittest.main()
