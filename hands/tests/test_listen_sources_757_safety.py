"""Safety tests for hands/lib/teeny_hands/listen/sources.py."""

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
from teeny_hands.listen import sources  # noqa: E402

T0 = 1_789_369_200.0


class ListenSourcesSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("LISTEN_CACHE_ENABLED=0\nSAFETY_JUDGE=0\n", encoding="utf-8")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_base_rejects_non_http_local_schemes_and_credentials(self) -> None:
        for bad_url in ("file://localhost/etc/passwd", "ftp://127.0.0.1/feed", "https://user:pass@lobste.rs"):
            with self.subTest(base=bad_url):
                (self.root / "secrets" / "teeny.env").write_text(
                    f"LISTEN_LOBSTERS_BASE={bad_url}\nLISTEN_CACHE_ENABLED=0\nSAFETY_JUDGE=0\n",
                    encoding="utf-8",
                )
                hand._ENV_CACHE = None
                with self.assertRaises(hand.HandError):
                    sources.lobsters(5)

        (self.root / "secrets" / "teeny.env").write_text(
            "LISTEN_LOBSTERS_BASE=http://127.0.0.1:8080\nLISTEN_CACHE_ENABLED=0\nSAFETY_JUDGE=0\n",
            encoding="utf-8",
        )
        hand._ENV_CACHE = None
        self.assertEqual(sources._base(sources.LOBSTERS_BASE), "http://127.0.0.1:8080")  # noqa: SLF001

    def test_sources_validate_limits_and_survive_non_list_tags_or_non_dict_results(self) -> None:
        for bad_max in (True, False, 0, -1, 1000):
            with self.subTest(lobsters_max=bad_max), self.assertRaises(hand.HandError):
                sources.lobsters(bad_max)  # type: ignore[arg-type]
            with self.subTest(github_max=bad_max), self.assertRaises(hand.HandError):
                sources.github(bad_max)  # type: ignore[arg-type]
            with self.subTest(arxiv_max=bad_max), self.assertRaises(hand.HandError):
                sources.arxiv(bad_max)  # type: ignore[arg-type]

        for bad_days in (True, False, 0, -1, 1_000_000):
            with self.subTest(github_days=bad_days), self.assertRaises(hand.HandError):
                sources.github(5, days=bad_days)  # type: ignore[arg-type]

        with mock.patch.object(
            sources.CACHE,
            "cached",
            return_value=[{"short_id": "abc", "title": "Story", "tags": 12345}],
        ):
            got_lob = sources.lobsters(5)
        self.assertEqual(len(got_lob), 1)
        self.assertEqual(got_lob[0]["tags"], [])

        with mock.patch("teeny_hands.hn.reads.search", return_value={"results": ["not-a-dict", {"id": 7, "title": "ok"}]}):
            got_hn = sources.hn("agents", 2, 5)
        self.assertEqual(len(got_hn), 1)
        self.assertEqual(got_hn[0]["ref"], "7")


if __name__ == "__main__":
    unittest.main()
