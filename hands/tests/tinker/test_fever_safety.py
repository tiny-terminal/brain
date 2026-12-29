"""Safety tests for hands/lib/teeny_hands/tinker/fever.py."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from teeny_hands import hand
from teeny_hands.tinker import fever

T0 = 1_789_369_200.0


class TinkerFeverSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("DRY_RUN=0\n", encoding="utf-8")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_fit_and_fed_handle_non_strings_and_scrub_lone_surrogates(self) -> None:
        self.assertEqual(fever.fit(None), (None, "short"))  # type: ignore[arg-type]
        self.assertEqual(fever.fit(12345), (None, "short"))  # type: ignore[arg-type]
        self.assertIsNone(fever._fed(None))  # type: ignore[arg-type]

        line, why = fever.fit("a loud opinionated argument\ud800about synthetic benchmarks")
        self.assertEqual(why, "")
        assert line is not None
        self.assertNotIn("\ud800", line)
        self.assertIn("?", line)

    def test_hottest_tolerates_nan_bool_non_numeric_and_short_judge_scores(self) -> None:
        texts = ["alpha candidate", "beta candidate", "gamma candidate", "delta candidate"]
        with mock.patch("teeny_hands.tinker.jobs.judge", return_value=[float("nan"), True, 9.5, "bad"]):
            ranked = fever.hottest("who is wrong?", texts)
        self.assertEqual(ranked[0], "gamma candidate")
        self.assertCountEqual(ranked, texts)

        with mock.patch("teeny_hands.tinker.jobs.judge", return_value=[4.0]):
            ranked_short = fever.hottest("who is wrong?", texts)
        self.assertEqual(ranked_short[0], "alpha candidate")
        self.assertEqual(len(ranked_short), 4)

        with mock.patch("teeny_hands.tinker.jobs.judge", return_value={"not": "a list"}):
            self.assertEqual(fever.hottest("who is wrong?", texts), texts)

    def test_last_obsession_falls_back_past_corrupt_latest_day_and_write_cleans_up_temp_files(self) -> None:
        folder = fever._folder()
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "2026-12-23.json").write_text(
            json.dumps({fever.OBSESSION: "an earlier loud obsession with compiler microbenchmarks"}),
            encoding="utf-8",
        )
        (folder / "2026-12-24.json").write_text("{corrupt json", encoding="utf-8")
        self.assertEqual(fever._last_obsession(), "an earlier loud obsession with compiler microbenchmarks")

        target = self.root / "state" / "tinker" / "FEVER.md"
        fever._write(target, "initial page\n")
        with mock.patch("os.replace", side_effect=OSError("replace failed")):
            with self.assertRaises(OSError):
                fever._write(target, "replacement\ud800page\n")
        self.assertEqual(list(target.parent.glob("*.tmp")), [])
        self.assertEqual(target.read_text(encoding="utf-8"), "initial page\n")


if __name__ == "__main__":
    unittest.main()
