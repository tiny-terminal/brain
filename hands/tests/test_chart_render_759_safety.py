"""Safety tests for teeny_hands.chart.render: NAME_MAX coin/days bounds, leading-dash coins, and non-pathlike/directory output paths."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from teeny_hands import hand
from teeny_hands.chart import render


class ChartRenderSafety759Test(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        self.env = mock.patch.dict(os.environ, {"TEENY_ROOT": str(self.root), "TEENY_NOW": "1789369200"})
        self.env.start()
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        self.env.stop()
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_path_for_refuses_leading_hyphen_overlong_coin_and_excessive_days(self) -> None:
        for bad_coin in ("-flag", "a" * 65, "a" * 300):
            with self.assertRaises(hand.Refused, msg=bad_coin):
                render.path_for(bad_coin, 7)
        for bad_days in (36501, 10**50):
            with self.assertRaises(hand.Refused, msg=repr(bad_days)):
                render.path_for("tiny-humans-ai", bad_days)
        ok_path = render.path_for("a" * 64, 365)
        self.assertLess(len(ok_path.name.encode("utf-8")), 255)

    def test_render_refuses_non_pathlike_empty_or_directory_paths_up_front(self) -> None:
        candles = [(1, 1.0, 2.0, 0.5, 1.5)]
        out_dir = self.root / "existing_dir"
        out_dir.mkdir()
        for bad_path in (None, 123, "", "   ", ".", out_dir):
            with self.assertRaises(hand.Refused, msg=repr(bad_path)):
                render.render(candles, bad_path)  # type: ignore[arg-type]
        self.assertEqual(list(self.root.glob(".chart.*")), [])


if __name__ == "__main__":
    unittest.main()
