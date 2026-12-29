"""Safety tests for hands/lib/teeny_hands/remake/source.py (#757)."""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))

from teeny_hands import hand  # noqa: E402
from teeny_hands.remake import source  # noqa: E402

FETCH_ID = "0123456789abcdef0123456789abcdef"


def valid_fetch(video_id: str = "7300") -> dict:
    return {
        "fetch_id": FETCH_ID,
        "source": {
            "source": "tiktok",
            "video_id": video_id,
            "url": f"https://www.tiktok.com/@someone/video/{video_id}",
            "title": "a dance",
            "uploader": "someone",
            "seconds": 30.0,
            "views": 1000,
            "age_limit": 0,
            "live": False,
            "category": None,
            "published_at": "2026-11-18T05:00:00Z",
            "width": 720,
            "height": 1280,
        },
        "excerpt": {"start": 0.0, "seconds": 3.0},
        "aspect": "9:16",
        "fps": 30.0,
        "shots": [{"n": 1, "start": 0.0, "seconds": 3.0, "frame": "shot-1.jpg"}],
        "files": ["source.mp4", "audio.m4a", "shot-1.jpg"],
    }


class RemakeSourceSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("SAFETY_JUDGE=0\n", encoding="utf-8")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_checked_fetch_rejects_duplicate_or_unreferenced_files_and_bad_shot_start(self) -> None:
        for bad_files in (
            ["source.mp4", "source.mp4", "shot-1.jpg"],
            ["source.mp4", "shot-1.jpg", "shot-2.jpg"],
        ):
            with self.subTest(files=bad_files):
                got = valid_fetch()
                got["files"] = bad_files
                with self.assertRaises(source.Problem):
                    source.checked_fetch(got, "7300")

        for bad_start in (True, False, -0.1, 3601, float("nan"), float("inf"), "0"):
            with self.subTest(start=bad_start):
                got = valid_fetch()
                got["shots"][0]["start"] = bad_start
                with self.assertRaises(source.Problem):
                    source.checked_fetch(got, "7300")

        ok = valid_fetch()
        ok["shots"][0]["start"] = None
        self.assertEqual(source.checked_fetch(ok, "7300")["fetch_id"], FETCH_ID)

    def test_source_fields_rejects_non_finite_or_negative_metrics_and_cross_host_url(self) -> None:
        fallback_url = "https://www.tiktok.com/@someone/video/7300"
        for bad_val in (float("nan"), float("inf"), float("-inf"), -1):
            with self.subTest(bad_val=bad_val):
                got = valid_fetch()
                for key in ("seconds", "views", "age_limit", "width", "height"):
                    got["source"][key] = bad_val
                fields = source.source_fields(got, fallback_url)
                for key in ("seconds", "views", "age_limit", "width", "height"):
                    self.assertIsNone(fields[key], key)

        got = valid_fetch()
        got["source"]["url"] = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        self.assertEqual(source.source_fields(got, fallback_url)["url"], fallback_url)

    def test_magic_rejects_truncated_and_invalid_box_size_headers(self) -> None:
        for name, bad_bytes in (
            ("shot-1.jpg", b"\xff\xd8\xff"),
            ("source.mp4", b"\x00\x00\x00\x08ftyp"),
            ("audio.m4a", b"\x00\x00\x00\x04ftypM4A "),
            ("source.mp4", b"\x00\x00\x00\x18ftypisom"),
            ("source.mp4", b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00"),
            ("source.mp4", b"\x00\x00\x00\x0cftypisom\x00\x00\x00\x00"),
            ("source.mp4", b"\x00\x00\x00\x01ftyp\x00\x00\x00\x00\x00\x00\x00\x14isom\x00\x00\x00\x00"),
            ("source.mp4", b"\x00\x00\x00\x01ftyp\x00\x00\x00\x00\x00\x00\x00\x20isom\x00\x00\x00\x00"),
        ):
            with self.subTest(name=name, size=len(bad_bytes)):
                self.assertFalse(source.magic(name, bad_bytes))
        self.assertTrue(source.magic("source.mp4", b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2"))
        self.assertTrue(source.magic("source.mp4", b"\x00\x00\x00\x01ftyp\x00\x00\x00\x00\x00\x00\x00\x18isom\x00\x00\x02\x00"))
        self.assertTrue(source.magic("source.mp4", b"\x00\x00\x00\x00ftypisom\x00\x00\x02\x00"))
        self.assertTrue(source.magic("shot-1.jpg", b"\xff\xd8\xff\xe0jpeg"))

    def test_keep_does_not_leave_orphan_folder_on_nan_or_surrogate_and_sweep_handles_symlinks(self) -> None:
        media = source.media_dir("remake")
        for label, bad_answer in (
            ("nan", {"usable": False, "cost": float("nan")}),
            ("surrogate", {"usable": False, "why": "\ud800"}),
        ):
            with self.subTest(label=label):
                final = media / f"tt-{label}"
                with self.assertRaises((ValueError, UnicodeEncodeError)):
                    source.keep(final, "study.json", bad_answer, None, readable=True)
                self.assertFalse(final.exists())

        # Dangling symlink older than keep_hours is removed without following outside targets;
        # non-positive or boolean keep_hours will not wipe fresh folders.
        fresh = media / "fresh"
        fresh.mkdir()
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "keep.txt").write_text("safe", encoding="utf-8")
        dangling = media / "dangling"
        dangling.symlink_to(self.root / "missing-target")
        old_time = time.time() - 10 * 3600
        os.utime(dangling, (old_time, old_time), follow_symlinks=False)

        source.sweep("remake", False)  # type: ignore[arg-type]
        source.sweep("remake", 0)
        self.assertTrue(fresh.exists())

        source.sweep("remake", 2)
        self.assertFalse(dangling.is_symlink())
        self.assertTrue(fresh.exists())
        self.assertTrue((outside / "keep.txt").exists())


if __name__ == "__main__":
    unittest.main()
