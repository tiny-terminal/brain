"""Safety tests for hands/lib/teeny_hands/x/metrics.py."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands import hand  # noqa: E402
from teeny_hands.x import metrics  # noqa: E402

T0 = 1_789_369_200.0


class XMetricsSafetyTest(unittest.TestCase):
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

    def test_refresh_handles_malformed_own_posts_non_dict_metrics_and_overflow_counters(self) -> None:
        conn = metrics.db()
        try:
            with hand.transaction(conn):
                conn.execute(
                    "INSERT INTO x_posts (id, kind, text, created_at) VALUES ('p1', 'post', 'one', ?),"
                    " ('p2', 'post', 'two', ?), ('p_nan', 'post', 'corrupt', 'nan')",
                    (T0 - 7200, T0 - 7200),
                )
        finally:
            conn.close()

        class FakeX:
            def own_posts(self, ids):
                return [
                    "not-a-dict",
                    {"no_id": True},
                    {"id": "p1", "metrics": ["not-a-dict"]},
                    {
                        "id": "p2",
                        "metrics": {
                            "likes": True,
                            "replies": -4,
                            "reposts": 10**25,
                            "quotes": 7,
                            "impressions": "bad",
                            "bookmarks": 3,
                        },
                    },
                ]

        got = metrics.refresh(x=FakeX())  # type: ignore[arg-type]
        self.assertEqual(len(got["recorded"]), 2)
        listed = metrics.listing(days=7)["metrics"]
        by_id = {m["post_id"]: m for m in listed}
        self.assertNotIn("likes", by_id["p1"])
        self.assertNotIn("likes", by_id["p2"])
        self.assertNotIn("replies", by_id["p2"])
        self.assertEqual(by_id["p2"]["reposts"], (1 << 63) - 1)
        self.assertEqual(by_id["p2"]["quotes"], 7)
        self.assertNotIn("impressions", by_id["p2"])
        self.assertEqual(by_id["p2"]["bookmarks"], 3)

    def test_listing_rejects_bool_negative_or_oversized_days(self) -> None:
        for bad_days in (True, False, -1, 100_000, "7"):
            with self.subTest(days=bad_days), self.assertRaises(hand.HandError):
                metrics.listing(days=bad_days)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
