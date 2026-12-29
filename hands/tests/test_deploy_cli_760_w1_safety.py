"""Safety regression tests for hands/lib/teeny_hands/deploy/cli.py."""
from __future__ import annotations

import argparse
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from teeny_hands import hand
from teeny_hands.deploy import cli


class DeployCli760SafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        self.sites = self.root / "www"
        (self.root / "secrets" / "teeny.env").write_text(
            f"DRY_RUN=0\nDEPLOY=1\nDEPLOY_ROOT={self.sites}\nDEPLOY_DOMAIN=teeny.example.com\n"
        )
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def run_cli(self, *argv: str) -> tuple[int, dict]:
        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(list(argv))
        return code, json.loads(out.getvalue().strip().splitlines()[-1])

    def test_bounded_enforces_ascii_digits_and_argument_type_error(self) -> None:
        parse = cli._bounded(1, 500, "--max")
        for bad in ("", "0", "501", "-1", "+5", " 5 ", "1_0", "\u0665", "abc", "1" * 5000):
            with self.assertRaisesRegex(argparse.ArgumentTypeError, r"^--max is 1\.\.500$", msg=repr(bad[:20])):
                parse(bad)
        self.assertEqual(parse("1"), 1)
        self.assertEqual(parse("500"), 500)

    def test_unpublish_rejects_blank_control_surrogate_and_overlong_notes(self) -> None:
        live = self.sites / "crab-site"
        live.mkdir(parents=True)
        (live / "index.html").write_text("<p>hi</p>")

        for bad_note in ("", "   ", "\u200b", "retired\u200bcleanly", "bad\u2028line", "bad\u2029para", "bad\x00note", "bad\nline", "bad\x1b[31m", "bad\x85", "bad\ud800", "x" * 301):
            code, got = self.run_cli("unpublish", "crab-site", "--note", bad_note)
            self.assertEqual(code, 1, repr(bad_note))
            self.assertEqual(got, {"ok": False, "error": "bad arguments to hands/deploy"})
            self.assertTrue(live.is_dir())

        code, got = self.run_cli("unpublish", "crab-site", "--note", "  retired cleanly  ")
        self.assertEqual((code, got["unpublished"]), (0, "crab-site"))
        self.assertFalse(live.exists())
        code, listed = self.run_cli("list", "--max", "5")
        self.assertEqual((code, listed["deploys"][0]["note"]), (0, "retired cleanly"))


if __name__ == "__main__":
    unittest.main()
