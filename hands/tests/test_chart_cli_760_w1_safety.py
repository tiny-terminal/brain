"""Safety regression tests for hands/lib/teeny_hands/chart/cli.py."""
from __future__ import annotations

import argparse
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from teeny_hands import hand
from teeny_hands.chart import candles, cli

T0 = 1_789_369_200.0


class ChartCli760SafetyTest(unittest.TestCase):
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

    def test_coin_enforces_leading_alnum_and_filename_safe_length(self) -> None:
        self.assertEqual(cli._coin("tiny-humans-ai"), "tiny-humans-ai")
        self.assertEqual(cli._coin("a" * 64), "a" * 64)
        for bad in ("-tiny", "_tiny", "--", "a" * 65, "a" * 240, "../etc", "tiny\x00", "tiny\ud800"):
            with self.assertRaises(argparse.ArgumentTypeError, msg=repr(bad)):
                cli._coin(bad)

    def test_days_rejects_leading_zeros_and_over_4300_digit_strings(self) -> None:
        for bad in ("0", "01", "07", "007", "1" * 5000, "0" * 5000 + "7"):
            with self.assertRaises(argparse.ArgumentTypeError, msg=repr(bad[:20])):
                cli._days(bad)
        for ok in cli.DAYS:
            self.assertEqual(cli._days(str(ok)), ok)

    def test_read_validates_coin_and_days_before_network_fetch(self) -> None:
        with mock.patch.object(candles, "fetch") as mocked_fetch:
            for bad_ns in (
                argparse.Namespace(coin="../etc/passwd", days=7),
                argparse.Namespace(coin="-flag", days=7),
                argparse.Namespace(coin="a" * 230, days=7),
                argparse.Namespace(coin="tiny", days=True),
                argparse.Namespace(coin="tiny", days=2),
                argparse.Namespace(coin="tiny", days=-7),
            ):
                with self.assertRaises(hand.Refused, msg=repr(bad_ns)):
                    cli._read(bad_ns, None)
            mocked_fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
