"""Safety regression tests for teeny_hands.moltbook.cli (Run #759)."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from moltbook.support import Scratch
from teeny_hands.moltbook import cli

MOLTBOOK = Path(__file__).resolve().parents[2] / "moltbook"


class MoltbookCliSafety759Test(Scratch):
    def test_bounded_rejects_non_ascii_underscores_plus_and_whitespace(self):
        parse = cli._bounded(1, 50, "--max")
        for bad in ("\u0661\u0660", "1_0", "+10", " 10 ", "", "0", "51", "-1"):
            with self.subTest(bad=bad), self.assertRaises(argparse.ArgumentTypeError):
                parse(bad)
        self.assertEqual(parse("1"), 1)
        self.assertEqual(parse("50"), 50)

    def test_hours_rejects_underscores_signs_non_finite_and_whitespace(self):
        for bad in ("1_0", "+2", " 2 ", "nan", "inf", "-1", "0.05", "168.1", "2.", ".5"):
            with self.subTest(bad=bad), self.assertRaises(argparse.ArgumentTypeError):
                cli._hours(bad)
        self.assertEqual(cli._hours("0.1"), 0.1)
        self.assertEqual(cli._hours("168"), 168.0)

    def test_verify_rejects_non_positive_and_64bit_overflow_ids_cleanly(self):
        for bad_id in ("0", "-5", "1_0", str(1 << 80)):
            done = subprocess.run(
                [sys.executable, "-I", "-B", str(MOLTBOOK), "verify", bad_id, "--answer", "4"],
                capture_output=True,
                text=True,
                env=os.environ,
                timeout=30,
            )
            self.assertEqual(done.returncode, 1, bad_id)
            out = json.loads(done.stdout.strip())
            self.assertEqual(out["ok"], False)
            self.assertIn("bad arguments", out["error"])
