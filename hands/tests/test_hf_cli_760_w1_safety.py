"""Safety regression tests for hands/lib/teeny_hands/hf/cli.py."""
from __future__ import annotations

import argparse
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from teeny_hands import hand
from teeny_hands.hf import cli

T0 = 1_789_369_200.0


class HfCli760SafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("DRY_RUN=1\nHF_UPLOADS_PER_DAY=3\n")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def run_cli(self, argv: list[str], stdin_text: str | None = None) -> tuple[int, dict]:
        out = io.StringIO()
        err = io.StringIO()
        fake_in = io.StringIO(stdin_text) if stdin_text is not None else io.StringIO("")
        with mock.patch("sys.stdin", fake_in), redirect_stdout(out), redirect_stderr(err):
            code = cli.main(argv)
        return code, json.loads(out.getvalue().strip().splitlines()[-1])

    def test_bounded_requires_plain_ascii_digits_and_raises_argument_type_error(self) -> None:
        parse = cli._bounded(1, 100, "--max")
        for bad in ("", "0", "101", "-1", "+5", " 5 ", "1_0", "\u0665", "abc", "1" * 5000):
            with self.assertRaisesRegex(argparse.ArgumentTypeError, r"^--max is 1\.\.100$", msg=repr(bad[:20])):
                parse(bad)
        self.assertEqual(parse("1"), 1)
        self.assertEqual(parse("100"), 100)

        code, got = self.run_cli(["status", "--max", "10"])
        self.assertEqual((code, got["releases"]), (0, []))
        code, got = self.run_cli(["status", "--max", "\u0665"])
        self.assertEqual(code, 1)

    def test_publish_refuses_control_and_surrogate_chars_before_recording_row(self) -> None:
        cases = (
            ('{"repo": "embryo\\u0000", "dir": "embryo", "message": "v1"}', "repo"),
            ('{"repo": "embryo", "dir": "embryo\\ud800", "message": "v1"}', "path"),
            ('{"repo": "embryo", "dir": "embryo", "message": "v1\\u001b[31m"}', "message"),
            ('{"repo": "embryo", "dir": "embryo", "message": "v1\\u0085"}', "message"),
            ('{"repo": "embryo", "dir": "embryo", "message": "v1\\ud800"}', "message"),
        )
        for raw, expected_rule in cases:
            code, got = self.run_cli(["publish"], stdin_text=raw)
            self.assertEqual((code, got.get("rule")), (2, expected_rule), raw)

        code, status = self.run_cli(["status"])
        self.assertEqual((code, status["releases"]), (0, []))


if __name__ == "__main__":
    unittest.main()
