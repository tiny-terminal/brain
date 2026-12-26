"""Safety tests for hands/lib/teeny_hands/trend/digg.py."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands import hand  # noqa: E402
from teeny_hands.trend import digg  # noqa: E402

T0 = 1_789_369_200.0
CLUSTER = "123e4567-e89b-12d3-a456-426614174000"


class TrendDiggSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("SAFETY_JUDGE=0\n", encoding="utf-8")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_top_and_posts_reject_trailing_newlines_non_strings_and_invalid_limits(self) -> None:
        for bad_topic in ("ai\n", None, 123):
            with self.subTest(topic=bad_topic), self.assertRaises(hand.HandError):
                digg.top(bad_topic, 5)  # type: ignore[arg-type]

        for bad_cluster in (CLUSTER + "\n", None, 123):
            with self.subTest(cluster=bad_cluster), self.assertRaises(hand.HandError):
                digg.posts(bad_cluster)  # type: ignore[arg-type]

        with mock.patch("teeny_hands.trend.digg._feed", side_effect=AssertionError("must not call _feed")):
            for bad_limit in (True, False, 0, -1, 10_000):
                with self.subTest(limit=bad_limit), self.assertRaises(hand.HandError):
                    digg.top("ai", bad_limit)  # type: ignore[arg-type]

    def test_unwrap_and_feed_wrap_deeply_nested_json_as_digg_error(self) -> None:
        deep_bytes = (b"[" * 2000) + (b"]" * 2000)
        with self.assertRaises(digg.DiggError) as ctx:
            digg.unwrap("digg_get_post", deep_bytes)
        self.assertEqual(ctx.exception.reason, "bad_json")

        with mock.patch("teeny_hands.trend.digg._send", return_value=deep_bytes), \
             self.assertRaises(digg.DiggError) as ctx2:
            digg._feed("ai", None)  # noqa: SLF001
        self.assertEqual(ctx2.exception.reason, "bad_json")


if __name__ == "__main__":
    unittest.main()
