"""Safety regression tests for hands/lib/teeny_hands/goals/cli.py."""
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
from teeny_hands.goals import cli

T0 = 1_789_369_200.0


def _goal_body(**overrides) -> dict:
    out = {
        "instruction": "gain ten followers on X this week",
        "component": "attention",
        "channel": "x",
        "family": "x-followers",
        "deadline_days": 7,
        "check": {"kind": "stats_delta", "params": {"source": "x", "metric": "followers", "at_least": 10}},
    }
    out.update(overrides)
    return out


class GoalsCli760SafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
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

    def test_limit_requires_plain_ascii_digits_in_range(self) -> None:
        self.assertEqual(cli._limit("1"), 1)
        self.assertEqual(cli._limit("500"), 500)
        for bad in ("", "0", "501", "-1", "+10", " 10 ", "1_0", "\u0665", "abc", "1" * 5000):
            with self.assertRaisesRegex(argparse.ArgumentTypeError, r"^--limit is 1\.\.500$", msg=repr(bad[:20])):
                cli._limit(bad)

    def test_propose_source_rejects_blank_control_surrogate_and_overlong(self) -> None:
        payload = json.dumps(_goal_body())
        for bad_source in ("", "   ", "op\x00", "op\n", "op\x1b[31m", "op\x85", "op\ud800", "s" * 121):
            code, got = self.run_cli(["propose", "--source", bad_source], stdin_text=payload)
            self.assertEqual(code, 1, repr(bad_source))
            self.assertEqual(got, {"ok": False, "error": "bad arguments to hands/goals"})

        code, got = self.run_cli(["propose", "--source", "  operator  "], stdin_text=payload)
        self.assertEqual(code, 0)
        code, listed = self.run_cli(["list", "--limit", "10"])
        self.assertEqual((code, listed["goals"][0]["source"]), (0, "operator"))

    def test_propose_rejects_control_chars_and_lone_surrogates_in_stdin_body(self) -> None:
        for raw_json in (
            '{"instruction": "gain ten followers\\ud800now", "component": "attention", "channel": "x",'
            ' "family": "x-followers", "deadline_days": 7,'
            ' "check": {"kind": "stats_delta", "params": {"source": "x", "metric": "followers", "at_least": 10}}}',
            '{"instruction": "gain ten followers\\u001b[31mnow", "component": "attention", "channel": "x",'
            ' "family": "x-followers", "deadline_days": 7,'
            ' "check": {"kind": "stats_delta", "params": {"source": "x", "metric": "followers", "at_least": 10}}}',
            '{"instruction": "gain ten followers\\u0085now", "component": "attention", "channel": "x",'
            ' "family": "x-followers", "deadline_days": 7,'
            ' "check": {"kind": "stats_delta", "params": {"source": "x", "metric": "followers", "at_least": 10}}}',
        ):
            code, got = self.run_cli(["propose"], stdin_text=raw_json)
            self.assertEqual(code, 1)
            self.assertIn("control or surrogate", got["error"])

        code, listed = self.run_cli(["list"])
        self.assertEqual((code, listed["goals"]), (0, []))


if __name__ == "__main__":
    unittest.main()
