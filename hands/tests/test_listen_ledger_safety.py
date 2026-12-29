"""Safety tests for hands/lib/teeny_hands/listen/ledger.py."""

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
from teeny_hands.listen import ledger  # noqa: E402

T0 = 1_789_369_200.0


class ListenLedgerSafetyTest(unittest.TestCase):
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

    def test_record_handles_overflow_scores_booleans_surrogates_and_nan_extras(self) -> None:
        got = ledger.record([
            {
                "source": "github",
                "ref": "repo/1",
                "title": "bad\ud83dtitle",
                "score": float("inf"),
                "comments": True,
                "summary": "sum\ud800mary",
                "at": float("nan"),
            },
            {
                "source": "hn",
                "ref": "2",
                "title": "huge score",
                "score": 10**25,
                "comments": -(10**25),
            },
            {
                "source": "lobsters",
                "ref": "id\ud800",
                "title": "surrogate ref",
                "score": 3,
                "comments": 1,
            },
        ])
        self.assertIn(("lobsters", "id\ud800"), got)
        self.assertIn(("lobsters", "id?"), got)
        conn = ledger.db()
        try:
            conn.execute(
                "INSERT INTO listen_heard (source, ref, title, score, comments, extra, first_seen, last_seen)"
                " VALUES ('hn', '3', 'corrupt extra', 1, 0, '[]', ?, ?)",
                (T0, T0),
            )
        finally:
            conn.close()
        dig = ledger.digest(7, 10)
        self.assertEqual(dig["counts"]["github"], 1)
        self.assertEqual(dig["counts"]["hn"], 2)
        gh_item = dig["heard"]["github"][0]
        self.assertEqual(gh_item["score"], 0)
        self.assertEqual(gh_item["comments"], 0)
        hn_top = dig["heard"]["hn"][0]
        self.assertEqual(hn_top["score"], (1 << 63) - 1)
        self.assertEqual(hn_top["comments"], -(1 << 63))


if __name__ == "__main__":
    unittest.main()
