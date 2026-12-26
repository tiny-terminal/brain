"""Safety tests for hands/lib/teeny_hands/remake/study.py (#757)."""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))

from teeny_hands import hand  # noqa: E402
from teeny_hands.guard import viewer  # noqa: E402
from teeny_hands.remake import study  # noqa: E402


class BadProbeIngest:
    def __init__(self, answer: object) -> None:
        self.answer = answer

    def probe(self, url: str) -> object:
        return self.answer


class RemakeStudySafetyTest(unittest.TestCase):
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

    def test_max_shot_seconds_and_model_handle_non_finite_overflow_and_whitespace(self) -> None:
        for raw in ("inf", "-inf", "Infinity", "-Infinity", "nan", "1" + "0" * 500):
            with self.subTest(raw=raw):
                (self.root / "secrets" / "teeny.env").write_text(
                    f"SAFETY_JUDGE=0\nREMAKE_MAX_SHOT_SECONDS={raw}\n",
                    encoding="utf-8",
                )
                hand._ENV_CACHE = None
                self.assertEqual(study.max_shot_seconds(), study.DEFAULT_MAX_SHOT)

        (self.root / "secrets" / "teeny.env").write_text(
            "SAFETY_JUDGE=0\nREMAKE_STUDY_MODEL=   \n",
            encoding="utf-8",
        )
        hand._ENV_CACHE = None
        self.assertEqual(study.model(), study.DEFAULT_MODEL)

    def test_reader_prevents_duplicate_person_refs_within_same_shot(self) -> None:
        flags = {name: False for name in study.FLAGS}
        raw = {
            "shots": [
                {
                    "people": [
                        {"ref": "B", "looks": "tall", "position": "left", "action": "stands"},
                        {"ref": "zzz", "looks": "short", "position": "right", "action": "waves"},
                        {"ref": "B", "looks": "other", "position": "center", "action": "nods"},
                    ],
                    "setting": "room",
                    "motion": "still",
                    "camera": "wide",
                    "speech": "",
                }
            ],
            "summary": "three people",
            "flags": flags,
        }
        got = study._reader(1)(raw)
        self.assertIsNotNone(got)
        refs = [p["ref"] for p in got["shots"][0]["people"]]
        self.assertEqual(refs, ["B", "A", "C"])

        # An earlier invalid ref must not take a later person's valid ref ("A").
        raw_preserve = {
            "shots": [
                {
                    "people": [
                        {"ref": "invalid", "looks": "tall", "position": "left", "action": "stands"},
                        {"ref": "A", "looks": "short", "position": "right", "action": "waves"},
                    ],
                    "setting": "room",
                    "motion": "still",
                    "camera": "wide",
                    "speech": "",
                }
            ],
            "summary": "two people",
            "flags": flags,
        }
        got_preserve = study._reader(1)(raw_preserve)
        self.assertIsNotNone(got_preserve)
        self.assertEqual([p["ref"] for p in got_preserve["shots"][0]["people"]], ["B", "A"])

    def test_non_dict_probe_refuses_under_fetch_rule(self) -> None:
        for bad_probe in (None, [], "bad"):
            with self.subTest(probe=bad_probe):
                with self.assertRaises(hand.Refused) as ctx:
                    study.study(
                        {"url": "https://www.tiktok.com/@someone/video/7300"},
                        ingest=BadProbeIngest(bad_probe),
                    )
                self.assertEqual(ctx.exception.detail["rule"], "fetch")

    def test_cached_usable_study_requires_media_files_on_disk(self) -> None:
        folder = self.root / "state" / "media" / "remake" / "tt-7300"
        folder.mkdir(parents=True)
        payload = {
            "study_id": "tt-7300",
            "usable": True,
            "audio": "state/media/remake/tt-7300/audio.m4a",
            "shots": [{"n": 1, "seconds": 3.0, "frame": "state/media/remake/tt-7300/shot-1.jpg"}],
        }
        (folder / "study.json").write_text(json.dumps(payload), encoding="utf-8")
        required = ("source.mp4", "audio.m4a", "shot-1.jpg")
        for fname in required:
            (folder / fname).write_bytes(b"ok")
        got = study._cached("tt-7300")
        self.assertIsNotNone(got)
        self.assertTrue(got["cached"])
        for missing in required:
            with self.subTest(missing=missing):
                (folder / missing).unlink()
                self.assertIsNone(study._cached("tt-7300"))
                (folder / missing).write_bytes(b"ok")
                self.assertIsNotNone(study._cached("tt-7300"))

    def test_keep_does_not_chmod_symlink_targets_and_assemble_guards_non_finite_cost(self) -> None:
        secret = self.root / "secret.txt"
        secret.write_text("private", encoding="utf-8")
        os.chmod(secret, 0o600)
        staging = self.root / "staging"
        staging.mkdir()
        (staging / "link.txt").symlink_to(secret)
        study._keep("tt-7300", {"study_id": "tt-7300", "usable": True}, staging, readable=True)
        self.assertEqual(stat.S_IMODE(secret.stat().st_mode), 0o600)

        got_fetch = {
            "shots": [{"n": 1, "start": 0.0, "seconds": 3.0, "frame": "shot-1.jpg"}],
            "files": ["source.mp4", "shot-1.jpg"],
            "excerpt": {"start": 0.0, "seconds": 3.0},
            "aspect": "9:16",
        }
        for bad_cost in (float("nan"), float("inf"), -5, True):
            with self.subTest(cost_micro=bad_cost):
                spend = viewer.Spend()
                spend.asks = 1
                spend.cost_micro = bad_cost  # type: ignore[assignment]
                assembled = study._assemble("tt-7300", "https://www.tiktok.com/@a/video/7300", got_fetch, {}, None, "err", spend, [])
                self.assertIsNone(assembled["cost_usd"])


if __name__ == "__main__":
    unittest.main()
