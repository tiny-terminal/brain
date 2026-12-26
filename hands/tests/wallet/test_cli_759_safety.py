"""Safety tests for teeny_hands.wallet.cli: >64-bit SQLite receipt ID overflow, ASCII integer bounds, and NUL/surrogate CLI strings."""

from __future__ import annotations

import argparse
import contextlib
import io
import json

from wallet.support import Scratch
from teeny_hands.wallet import cli


class WalletCliSafety759Test(Scratch):
    def run_cli(self, *argv: str) -> tuple[int, dict]:
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, json.loads(out.getvalue())

    def test_bounded_rejects_non_ascii_digits_booleans_and_non_numeric_strings(self) -> None:
        parse = cli._bounded(1, 500, "--max")
        self.assertEqual(parse("42"), 42)
        for bad in ("١٠", "abc", "", "0", "501", True, False):
            with self.assertRaises(argparse.ArgumentTypeError, msg=repr(bad)):
                parse(bad)  # type: ignore[arg-type]

    def test_receipt_cli_refuses_overflowing_64bit_ids_without_sqlite_overflow_error(self) -> None:
        for ref in ("99999999999999999999999999999", "buy-99999999999999999999999999999", "0", "buy-0"):
            code, payload = self.run_cli("receipt", ref)
            self.assertEqual(code, 2, (ref, payload))
            self.assertEqual(payload.get("rule"), "unknown")
            self.assertNotIn("OverflowError", json.dumps(payload))

    def test_cli_rejects_nul_and_lone_surrogates_in_operator_arguments(self) -> None:
        for bad in ("host\x00evil", "host\ud800"):
            code, payload = self.run_cli("bills", "add", "srv", "--usd", "10", "--note", bad)
            self.assertEqual(code, 1, payload)
            self.assertFalse(payload["ok"])
            self.assertNotIn("UnicodeEncodeError", payload["error"])
