"""Safety tests for hands/lib/teeny_hands/build/ledger.py."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = HERE.parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands import hand  # noqa: E402
from teeny_hands.build import ledger  # noqa: E402

T0 = 1_789_369_200.0


class BuildLedgerSafetyTest(unittest.TestCase):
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

    def test_listing_rejects_bool_non_positive_or_overflow_limits(self) -> None:
        self.assertEqual(ledger.listing(limit=10_000), {"jobs": []})
        for bad_limit in (True, False, 0, -1, 10_001, 10**25, "10"):
            with self.subTest(limit=bad_limit), self.assertRaises(hand.HandError):
                ledger.listing(limit=bad_limit)  # type: ignore[arg-type]

    def test_listing_survives_deeply_nested_json_columns(self) -> None:
        deep = "[" * 100_005 + "]" * 100_005
        conn = ledger.db()
        try:
            with hand.transaction(conn):
                conn.execute(
                    "INSERT INTO build_jobs (kind, slug, repo, text, workdir, status, claimed_at, verified)"
                    " VALUES ('self', 's1', 'r', 't', '/tmp/w', 'ok', ?, ?)",
                    (T0, deep),
                )
        finally:
            conn.close()
        got = ledger.listing(status="ok", limit=5)
        self.assertEqual(len(got["jobs"]), 1)
        self.assertIsInstance(got["jobs"][0]["verified"], str)


if __name__ == "__main__":
    unittest.main()
