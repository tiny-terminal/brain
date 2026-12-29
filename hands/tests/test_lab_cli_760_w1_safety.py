"""Safety regression tests for hands/lib/teeny_hands/lab/cli.py."""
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

from x import support  # noqa: F401
from teeny_hands import hand
from teeny_hands.lab import cli

T0 = 1_789_369_200.0


def _exp_body(**overrides) -> dict:
    out = {
        "surface": "x",
        "hypothesis": "a take beats my average",
        "format": "take",
        "posts": 2,
        "deadline_days": 7,
    }
    out.update(overrides)
    return out


class LabCli760SafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("")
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

    def test_bounded_requires_plain_ascii_digits_in_range(self) -> None:
        parse = cli._bounded(1, 100, "--limit")
        for bad in ("", "0", "101", "-1", "+10", " 10 ", "1_0", "\u0665", "abc", "1" * 5000):
            with self.assertRaisesRegex(argparse.ArgumentTypeError, r"^--limit is 1\.\.100$", msg=repr(bad[:20])):
                parse(bad)
        self.assertEqual(parse("1"), 1)
        self.assertEqual(parse("100"), 100)

    def test_propose_source_rejects_blank_control_surrogate_and_overlong(self) -> None:
        payload = json.dumps(_exp_body())
        for bad_source in ("", "   ", "dream\x00", "dream\n", "dream\x1b[31m", "dream\x85", "dream\ud800", "s" * 121):
            code, got = self.run_cli(["propose", "--source", bad_source], stdin_text=payload)
            self.assertEqual(code, 1, repr(bad_source))
            self.assertEqual(got, {"ok": False, "error": "bad arguments to hands/lab"})

        code, got = self.run_cli(["propose", "--source", "  dream  "], stdin_text=payload)
        self.assertEqual((code, got["proposed"]), (0, 1))

    def test_propose_and_conclude_reject_control_and_surrogate_chars_in_stdin(self) -> None:
        for bad_raw in (
            '{"surface": "x", "hypothesis": "take\\ud800wins", "format": "take", "posts": 1, "deadline_days": 7}',
            '{"surface": "x", "hypothesis": "take\\u001b[31mwins", "format": "take", "posts": 1, "deadline_days": 7}',
            '{"surface": "x", "hypothesis": "take\\u0085wins", "format": "take", "posts": 1, "deadline_days": 7}',
        ):
            code, got = self.run_cli(["propose"], stdin_text=bad_raw)
            self.assertEqual(code, 1)
            self.assertIn("control or surrogate", got["error"])

        code, got = self.run_cli(["propose"], stdin_text=json.dumps(_exp_body(posts=1)))
        self.assertEqual((code, got["proposed"]), (0, 1))

        for bad_conclude in (
            '{"id": 1, "verdict": "unclear", "lesson": "bad\\ud800lesson"}',
            '{"id": 1, "verdict": "unclear", "lesson": "bad\\u0000lesson"}',
            '{"id": 1, "verdict": "unclear", "lesson": "bad\\u001b[31mlesson"}',
        ):
            code, got = self.run_cli(["conclude"], stdin_text=bad_conclude)
            self.assertEqual(code, 1)
            self.assertIn("control or surrogate", got["error"])

        code, got = self.run_cli(["conclude"], stdin_text='{"id": 1, "verdict": "unclear", "lesson": "clean lesson"}')
        self.assertEqual((code, got["verdict"]), (0, "unclear"))


if __name__ == "__main__":
    unittest.main()
