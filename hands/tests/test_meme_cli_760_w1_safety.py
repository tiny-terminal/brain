"""Safety regression tests for hands/lib/teeny_hands/meme/cli.py."""
from __future__ import annotations

import argparse
import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from meme.support import Scratch
from meme.test_giphy import FakeGiphy, KEY, gif
from teeny_hands.meme import cli, giphy, templates


class MemeCli760SafetyTest(Scratch):
    def run_cli(self, argv: list[str], stdin_text: str | None = None) -> tuple[int, dict]:
        out = io.StringIO()
        err = io.StringIO()
        fake_in = io.StringIO(stdin_text) if stdin_text is not None else io.StringIO("")
        with mock.patch("sys.stdin", fake_in), redirect_stdout(out), redirect_stderr(err):
            code = cli.main(argv)
        return code, json.loads(out.getvalue().strip().splitlines()[-1])

    def test_bounded_requires_plain_ascii_digits_in_range(self) -> None:
        parse = cli._bounded(1, 100, "--max")
        for bad in ("", "0", "101", "-1", "+5", " 5 ", "1_0", "\u0665", "abc", "1" * 5000):
            with self.assertRaisesRegex(argparse.ArgumentTypeError, r"^--max is 1\.\.100$", msg=repr(bad[:20])):
                parse(bad)
        self.assertEqual(parse("1"), 1)
        self.assertEqual(parse("100"), 100)

    def test_templates_query_rejects_blank_control_surrogate_and_overlong(self) -> None:
        with mock.patch.object(templates, "listing", return_value={"templates": [], "count": 0}) as mocked:
            for bad_q in ("", "   ", "drake\x00", "drake\n", "drake\x1b[31m", "drake\x85", "drake\ud800", "q" * 201):
                code, got = self.run_cli(["templates", "--query", bad_q])
                self.assertEqual(code, 1, repr(bad_q))
                self.assertEqual(got, {"ok": False, "error": "bad arguments to hands/meme"})
            mocked.assert_not_called()

            code, got = self.run_cli(["templates", "--query", "  drake  ", "--max", "5"])
            self.assertEqual(code, 0)
            mocked.assert_called_once_with("drake", 5)

    def test_gif_search_refuses_control_and_surrogate_queries_before_network(self) -> None:
        self.env(GIPHY_API_KEY=KEY)
        fake = FakeGiphy(data=[gif("abc123")])
        with mock.patch.object(giphy, "_get", fake):
            for bad_q in ("cat\x00dog", "cat\x1b[31m", "cat\x7f", "cat\x85", "cat\ud800"):
                code, got = self.run_cli(["gif-search", bad_q])
                self.assertEqual((code, got.get("rule")), (2, "query"), repr(bad_q))
            self.assertEqual(fake.urls, [])

            code, got = self.run_cli(["gif-search", "robot dance", "--max", "2"])
            self.assertEqual((code, got["query"], len(got["gifs"])), (0, "robot dance", 1))

    def test_body_verbs_reject_nul_and_lone_surrogates_in_stdin(self) -> None:
        for verb in ("caption", "comic", "template"):
            for raw in ('{"alt": "bad\\ud800"}', '{"alt": "bad\\u0000"}'):
                code, got = self.run_cli([verb], stdin_text=raw)
                self.assertEqual(code, 1, (verb, raw))
                self.assertIn("NUL or surrogate", got["error"])


if __name__ == "__main__":
    unittest.main()
