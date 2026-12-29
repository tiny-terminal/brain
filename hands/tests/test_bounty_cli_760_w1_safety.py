"""Safety regression tests for hands/lib/teeny_hands/bounty/cli.py."""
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
from teeny_hands.bounty import actions, cli

T0 = 1_789_369_200.0


class BountyCliSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text(
            "WALLET_CLUSTER=devnet\n"
            "WALLET_MAX_PER_TX_USD=50\n"
            "WALLET_MAX_PER_DAY_USD=100\n"
            "WALLET_MAX_PER_RECIPIENT_WEEK_USD=60\n"
            "WALLET_SOL_USD=200\n"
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

    def test_id_parser_accepts_positive_64bit_ascii_and_rejects_bad_ids(self) -> None:
        self.assertEqual(cli._id("1"), 1)
        self.assertEqual(cli._id(str(2**63 - 1)), 2**63 - 1)
        for bad in ("", "0", "-1", "+1", " 1 ", "1_0", "\u0661", "abc", str(2**63), "1" * 5000):
            with self.assertRaises(argparse.ArgumentTypeError, msg=repr(bad)):
                cli._id(bad)

    def test_cli_id_verbs_reject_sqlite_overflow_and_non_ascii_without_crashing(self) -> None:
        for verb in ("get", "entries", "pay"):
            for bad in ("0", "-5", "\u0661", str(2**63), "1" * 5000):
                code, got = self.run_cli([verb, bad])
                self.assertEqual(code, 1)
                self.assertEqual(got, {"ok": False, "error": "bad arguments to hands/bounty"})

        code, got = self.run_cli(["get", "1"])
        self.assertEqual((code, got["rule"]), (2, "unknown"))

    def test_link_rejects_non_ascii_x_digits_and_empty_flag_values(self) -> None:
        opened = actions.open_bounty({
            "title": "best tiny tool",
            "rules": "reply with code",
            "prize_usdc": "10",
            "deadline": T0 + 7200,
            "channels": ["x", "moltbook"],
        })
        bid = str(opened["bounty"]["id"])

        for bad_args in (
            ["link", bid, "--x", "\u0661\u0662\u0663"],
            ["link", bid, "--x", "", "--moltbook", "post_1"],
            ["link", bid, "--x", "12345", "--moltbook", ""],
            ["link", bid, "--moltbook", "post_1\n"],
        ):
            code, got = self.run_cli(bad_args)
            self.assertEqual(code, 1, bad_args)
            self.assertFalse(got["ok"])

        code, got = self.run_cli(["link", bid, "--x", "1234567890", "--moltbook", "post_abc-1"])
        self.assertEqual(code, 0)
        self.assertEqual(got["bounty"]["x_post_id"], "1234567890")
        self.assertEqual(got["bounty"]["moltbook_post_id"], "post_abc-1")

    def test_body_verbs_reject_lone_surrogates_and_nul_before_db_write(self) -> None:
        for raw_json in (
            '{"title": "bad\\ud800title", "rules": "r", "prize_usdc": "5", "deadline": 1789379200}',
            '{"title": "bad\\u0000title", "rules": "r", "prize_usdc": "5", "deadline": 1789379200}',
        ):
            code, got = self.run_cli(["open"], stdin_text=raw_json)
            self.assertEqual(code, 1)
            self.assertIn("NUL or surrogate", got["error"])

        code, listed = self.run_cli(["list"])
        self.assertEqual((code, listed["bounties"]), (0, []))


if __name__ == "__main__":
    unittest.main()
