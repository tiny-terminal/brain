"""Safety tests for hands/lib/teeny_hands/trend/top.py."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
LIB = HERE.parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands import hand  # noqa: E402
from teeny_hands.trend import top  # noqa: E402

T0 = 1_789_369_200.0
CLUSTER = "123e4567-e89b-12d3-a456-426614174000"


class TrendTopSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("", encoding="utf-8")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_cache_key_rejects_trailing_newline_and_prevents_colon_underscore_collision(self) -> None:
        with self.assertRaises(hand.HandError):
            top.cache_key("2026-11-18:morning\n")

        rows_a = [{
            "clusterId": CLUSTER,
            "clusterUrlId": "s1\ud800",
            "title": "First\ud83d story",
            "url": "https://digg.com/tech/G1/s1\ud800",
            "publishedAt": "2026-11-18\ud800",
            "diggScore": 10,
        }]
        posts_a = [{"kind": "x", "body": "post body", "url": "https://x.com/i/1\ud800", "posted_at": "now\ud800"}]
        rows_b = [{"clusterId": CLUSTER, "clusterUrlId": "s2", "title": "Second story", "diggScore": 20}]
        with mock.patch("teeny_hands.trend.digg.top", return_value=rows_a), \
             mock.patch("teeny_hands.trend.digg.posts", return_value=({}, posts_a)):
            got_a = top.top("2026-11-18:morning", 5, 1, 2)
        self.assertFalse(got_a["cached"])
        self.assertEqual(got_a["stories"][0]["id"], "s1?")
        self.assertIn("?", got_a["stories"][0]["link"])

        with mock.patch("teeny_hands.trend.digg.top", return_value=rows_b), \
             mock.patch("teeny_hands.trend.digg.posts", return_value=({}, [])):
            got_b = top.top("2026-11-18_morning", 5, 1, 2)
        self.assertFalse(got_b["cached"])
        self.assertEqual(got_b["stories"][0]["id"], "s2")

        with mock.patch("teeny_hands.trend.digg.top", side_effect=AssertionError("must hit cache")):
            reread_a = top.top("2026-11-18:morning", 5, 1, 2)
        self.assertTrue(reread_a["cached"])
        self.assertEqual(reread_a["stories"][0]["id"], "s1?")

    def test_story_cleans_non_string_meta_and_respects_zero_most_limit(self) -> None:
        posts = [{"kind": "x", "body": "a post about tech"}]
        meta = {"clusterUrlId": "s1", "title": ["unscreened-list"], "count": True, "url": 12345}
        with mock.patch("teeny_hands.trend.digg.posts", return_value=(meta, posts)):
            got = top.story(CLUSTER, 0)
            x_got, _ = top.x_posts(CLUSTER, 0)
        self.assertEqual(got["posts"], [])
        self.assertEqual(x_got, [])
        self.assertNotIn("title", got["story"])
        self.assertNotIn("sources", got["story"])
        self.assertNotIn("link", got["story"])


    def test_pre_upgrade_colon_slot_snapshot_replays_without_refetch(self) -> None:
        import json as _json

        legacy_file = top._cache_dir() / "2026-11-18_morning.json"
        legacy_file.write_text(_json.dumps({
            "key": "2026-11-18:morning",
            "fetched_at": T0,
            "topics": ["ai", "tech"],
            "stories": [{"id": "s-legacy", "cluster": CLUSTER, "title": "Legacy slot", "score": 9}],
            "unavailable": [],
            "dropped_by_screen": 0,
            "source": "digg",
        }), encoding="utf-8")
        with mock.patch("teeny_hands.trend.digg.top", side_effect=AssertionError("should not fetch")):
            replayed = top.top("2026-11-18:morning", 5, 1, 1, fresh=False)
        self.assertTrue(replayed["cached"])
        self.assertEqual(replayed["stories"][0]["id"], "s-legacy")

    def test_top_sanitizes_lone_surrogates_in_returned_unavailable_errors(self) -> None:
        import json as _json
        from teeny_hands.trend import digg

        rows = [{"clusterId": CLUSTER, "clusterUrlId": "s1", "title": "Clean story", "diggScore": 15}]

        def topic_fetch(topic: str, _limit: int):
            if topic == digg.TOPICS[0]:
                raise digg.DiggError("failed", "rpc error \ud800")
            return rows

        with mock.patch("teeny_hands.trend.digg.top", side_effect=topic_fetch), \
             mock.patch("teeny_hands.trend.digg.posts", side_effect=digg.DiggError("failed", "posts err \ud800")):
            got = top.top("2026-11-18:err-slot", 5, 1, 2, fresh=True)
        encoded = _json.dumps(got, ensure_ascii=False).encode("utf-8")
        self.assertIn(b"rpc error ?", encoded)
        self.assertIn(b"posts err ?", encoded)
        self.assertEqual(len(got["unavailable"]), 2)

if __name__ == "__main__":
    unittest.main()
