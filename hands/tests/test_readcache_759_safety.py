"""Safety tests for teeny_hands.readcache: strict table names, surrogate resilience, and non-fatal cache degradation."""

from __future__ import annotations

import contextlib
import io
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from teeny_hands import hand, readcache


class ReadCacheSafety759Test(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("TEST_CACHE_ENABLED=1\n")
        self.env = mock.patch.dict(os.environ, {"TEENY_ROOT": str(self.root), "TEENY_NOW": "1700000000"})
        self.env.start()
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        self.env.stop()
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_table_name_rejects_trailing_newline_and_non_string(self) -> None:
        for bad in ("hn_cache\n", "hn_cache\nDROP TABLE x;", "", None, 123):
            with self.assertRaises(ValueError, msg=repr(bad)):
                readcache.ReadCache(bad, "API_KEY", {"item": 60.0}, "TEST_CACHE_ENABLED")  # type: ignore[arg-type]

    def test_lone_surrogates_and_nonfinite_floats_never_fail_a_live_fetch(self) -> None:
        cache = readcache.ReadCache("demo_cache", "API_KEY", {"item": 60.0}, "TEST_CACHE_ENABLED")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cache.cached("item", ("q\ud800",), lambda: {"text": "bad\ud800surrogate"}), {"text": "bad\ud800surrogate"})
            nan_out = cache.cached("item", ("nan",), lambda: {"score": float("nan")})
            self.assertTrue(nan_out["score"] != nan_out["score"])

    def test_corrupt_nonfinite_or_non_text_rows_and_oserror_degrade_to_miss(self) -> None:
        cache = readcache.ReadCache("demo_cache", "API_KEY", {"item": 60.0}, "TEST_CACHE_ENABLED")
        key = cache._key("item", ("k1",))
        conn = hand.open_db(cache.schema)
        try:
            conn.execute("INSERT INTO demo_cache VALUES (?, 'item', 'NaN', 1800000000)", (key,))
        finally:
            conn.close()
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(cache.cached("item", ("k1",), lambda: {"ok": 1}), {"ok": 1})
        self.assertIn("cache unreadable", err.getvalue())

        with mock.patch.object(hand, "open_db", side_effect=PermissionError("read-only state")), contextlib.redirect_stderr(io.StringIO()) as err2:
            self.assertEqual(cache.cached("item", ("k2",), lambda: {"live": True}), {"live": True})
        self.assertIn("PermissionError", err2.getvalue())

    def test_invalid_or_nonpositive_ttl_skips_caching_without_failing_read(self) -> None:
        cache = readcache.ReadCache("demo_cache", "API_KEY", {"zero": 0.0, "bad": True}, "TEST_CACHE_ENABLED")  # type: ignore[dict-item]
        calls = 0

        def fetch() -> dict[str, int]:
            nonlocal calls
            calls += 1
            return {"calls": calls}

        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cache.cached("zero", ("a",), fetch), {"calls": 1})
            self.assertEqual(cache.cached("zero", ("a",), fetch), {"calls": 2})
            self.assertEqual(cache.cached("bad", ("a",), fetch), {"calls": 3})
            self.assertEqual(cache.cached("missing_kind", ("a",), fetch), {"calls": 4})


if __name__ == "__main__":
    unittest.main()
