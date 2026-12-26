"""Safety tests for hands/lib/teeny_hands/remake/charts.py (#757)."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))

from teeny_hands import hand  # noqa: E402
from teeny_hands.remake import charts  # noqa: E402

T0 = 1_795_000_000.0
KEY = "AIzaSyTESTKEY-0123456789abcdefghijklmnop"


class FakeIngest:
    def __init__(self, entries: list[dict]) -> None:
        self.entries = entries
        self.calls = 0

    def listing(self, url: str, max_items: int = 15) -> list[dict]:
        self.calls += 1
        return list(self.entries)


class RemakeChartsSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text(
            "SAFETY_JUDGE=0\nREMAKE_TIKTOK_ACCOUNTS=alice\n",
            encoding="utf-8",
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

    def test_count_and_seconds_reject_non_ascii_digits_overflow_and_non_finite(self) -> None:
        for bad_count in ("²", "①", "٣", True, False, -1, 10**20):
            with self.subTest(bad_count=bad_count):
                self.assertIsNone(charts._count(bad_count))
        self.assertEqual(charts._count("42"), 42)

        for bad_sec in (10**400, float("nan"), float("inf"), float("-inf"), -0.1, True, False):
            with self.subTest(bad_sec=bad_sec):
                self.assertIsNone(charts._seconds(bad_sec))
        self.assertEqual(charts._seconds(15), 15.0)

    def test_get_json_handles_non_list_errors_dict_without_keyerror_or_key_leak(self) -> None:
        for payload in (
            {"error": {"errors": {"not_index_0": "x"}}},
            {"error": "invalid_request"},
            ["not", "a", "dict"],
        ):
            with self.subTest(payload=payload):
                body = io.BytesIO(json.dumps(payload).encode("utf-8"))
                err = urllib.error.HTTPError(
                    f"https://www.googleapis.com/youtube/v3/videos?key={KEY}",
                    400,
                    "Bad Request",
                    {},
                    body,
                )
                with mock.patch.object(charts._OPENER, "open", side_effect=err):
                    with self.assertRaises(charts.ProviderError) as ctx:
                        charts._get_json(f"https://www.googleapis.com/youtube/v3/videos?key={KEY}")
                self.assertNotIn(KEY, str(ctx.exception))
                self.assertTrue(ctx.exception.__suppress_context__)

    def test_corrupted_cache_entries_fall_back_to_fresh_and_negative_or_bool_limit_guarded(self) -> None:
        valid_entries = [
            {
                "url": "https://www.tiktok.com/@alice/video/101",
                "video_id": "101",
                "title": "robot dance",
                "uploader": "alice",
                "seconds": 20.0,
                "views": 500,
                "published_at": "2026-11-18T06:00:00Z",
            },
            {
                "url": "https://www.tiktok.com/@alice/video/102",
                "video_id": "102",
                "title": "second dance",
                "uploader": "alice",
                "seconds": 18.0,
                "views": 400,
                "published_at": "2026-11-18T06:00:00Z",
            },
        ]
        ingest = FakeIngest(valid_entries)
        cache_dir = self.root / "state" / "remake" / "charts"
        cache_dir.mkdir(parents=True, exist_ok=True)
        for bad_candidates in ([None], [{}], [{"id": "nocolon"}], [{"id": 123}]):
            with self.subTest(bad_candidates=bad_candidates):
                (cache_dir / "slot1.json").write_text(
                    json.dumps({"key": "slot1", "candidates": bad_candidates}),
                    encoding="utf-8",
                )
                got = charts.top("slot1", 5, ingest=ingest, get_json=lambda u: {})
                self.assertFalse(got["cached"])
                self.assertEqual([c["id"] for c in got["candidates"]], ["chart:tt:101", "chart:tt:102"])

        # With >=2 cached candidates, old left[:-1] returned ["chart:tt:101"] instead of [].
        got_neg = charts.top("slot1", -1, ingest=ingest, get_json=lambda u: {})
        self.assertTrue(got_neg["cached"])
        self.assertEqual(got_neg["candidates"], [])

        for bad_limit in (True, False):
            with self.subTest(bad_limit=bad_limit):
                with self.assertRaises(hand.HandError):
                    charts.top("slot1", bad_limit, ingest=ingest, get_json=lambda u: {})  # type: ignore[arg-type]

    def test_resolve_requires_matching_platform_url_and_tolerates_disappearing_cache_file(self) -> None:
        cache_dir = self.root / "state" / "remake" / "charts"
        cache_dir.mkdir(parents=True, exist_ok=True)
        (cache_dir / "bad.json").write_text(
            json.dumps(
                {
                    "key": "bad",
                    "candidates": [
                        {
                            "id": "chart:tt:dQw4w9WgXcQ",
                            "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                            "source": "youtube",
                            "title": "wrong host for tt",
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        self.assertIsNone(charts.resolve("chart:tt:dQw4w9WgXcQ"))

        (cache_dir / "gone.json").write_text("{}", encoding="utf-8")
        (cache_dir / "good.json").write_text(
            json.dumps(
                {
                    "key": "good",
                    "candidates": [
                        {
                            "id": "chart:tt:202",
                            "url": "https://www.tiktok.com/@alice/video/202",
                            "source": "tiktok",
                            "title": "dance 202",
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        real_stat = Path.stat

        def vanishing_stat(path_obj: Path, *args, **kwargs):
            if path_obj.name == "gone.json":
                raise FileNotFoundError(2, "No such file or directory", str(path_obj))
            return real_stat(path_obj, *args, **kwargs)

        with mock.patch.object(Path, "stat", autospec=True, side_effect=vanishing_stat):
            self.assertEqual(
                charts.resolve("chart:tt:202"),
                {
                    "url": "https://www.tiktok.com/@alice/video/202",
                    "source": "tiktok",
                    "title": "dance 202",
                },
            )


if __name__ == "__main__":
    unittest.main()
