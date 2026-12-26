"""Safety regression tests for hands/lib/teeny_hands/giveaway/cli.py."""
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

from giveaway.support import CAPS
from teeny_hands import hand
from teeny_hands.giveaway import cli

T0 = 1_789_369_200.0


class GiveawayCli760SafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text(
            "".join(f"{k}={v}\n" for k, v in CAPS.items())
        )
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

    def test_round_id_parser_enforces_positive_64bit_ascii(self) -> None:
        self.assertEqual(cli._round_id("1"), 1)
        self.assertEqual(cli._round_id(str(2**63 - 1)), 2**63 - 1)
        for bad in ("", "0", "-1", "+1", " 1 ", "1_0", "\u0661", "abc", str(2**63), "1" * 5000):
            with self.assertRaises(argparse.ArgumentTypeError, msg=repr(bad[:20])):
                cli._round_id(bad)

    def test_optional_round_id_verbs_accept_omitted_id_and_reject_bad_ids(self) -> None:
        code, got = self.run_cli(["status"])
        self.assertEqual((code, got["rounds"]), (0, []))

        code, got = self.run_cli(["status", "1"])
        self.assertEqual((code, got["rule"]), (2, "unknown"))

        for verb in ("status", "entries", "draw", "settle", "clawback"):
            for bad in ("0", "-1", "\u0661", str(2**63), "1" * 5000):
                code, got = self.run_cli([verb, bad])
                self.assertEqual(code, 1, (verb, bad[:20]))
                self.assertEqual(got, {"ok": False, "error": "bad arguments to hands/giveaway"})

    def test_judge_refuses_bool_float_nonpositive_and_overflow_ids_cleanly(self) -> None:
        for bad_id in (True, False, 0, -3, 1.5, 2**63, "\u0661"):
            payload = json.dumps({"round_id": bad_id, "entry_id": 1, "reasons": "good", "text": "drop #1"})
            code, got = self.run_cli(["judge"], stdin_text=payload)
            self.assertEqual((code, got.get("rule")), (2, "ids"), repr(bad_id))

            payload2 = json.dumps({"round_id": 1, "entry_id": bad_id, "reasons": "good", "text": "drop #1"})
            code2, got2 = self.run_cli(["judge"], stdin_text=payload2)
            self.assertEqual((code2, got2.get("rule")), (2, "ids"), repr(bad_id))

    def test_open_and_judge_reject_nul_and_lone_surrogates_in_stdin(self) -> None:
        for verb in ("open", "judge"):
            for raw in ('{"text": "bad\\ud800"}', '{"text": "bad\\u0000"}'):
                code, got = self.run_cli([verb], stdin_text=raw)
                self.assertEqual(code, 1)
                self.assertIn("NUL or surrogate", got["error"])


if __name__ == "__main__":
    unittest.main()
