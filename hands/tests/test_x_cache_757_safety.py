"""Safety tests for hands/lib/teeny_hands/x/cache.py."""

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
from teeny_hands.x import cache  # noqa: E402
from teeny_hands.x.model import SearchOptions  # noqa: E402

T0 = 1_789_369_200.0


class XCacheSafetyTest(unittest.TestCase):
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

    def test_digest_and_search_handle_lone_surrogates_and_malformed_list_items(self) -> None:
        class FakeX:
            def search_posts(self, query, options):
                return [{"id": "10", "text": "body\ud800"}, {"no_id": 1}, "bad-item"]  # type: ignore[list-item]

            def users_by_ids(self, ids):
                return [{"id": "u1", "username": "alice"}, {"missing_id": True}, "not-a-dict"]  # type: ignore[list-item]

        store = cache.CachedReads(FakeX(), cache.Ttl())  # type: ignore[arg-type]
        try:
            got = store.search_posts("query\ud800", SearchOptions())
            self.assertEqual(len(got), 3)
            cached_post = store.get_post("10")
            self.assertEqual(cached_post, {"id": "10", "text": "body\ud800"})
            users = store.users_by_ids(["u1", "u2"])
            self.assertEqual(users, [{"id": "u1", "username": "alice"}])
        finally:
            store.close()

    def test_corrupt_deep_json_row_degrades_to_miss_and_remember_closes_db(self) -> None:
        calls = 0

        class FakeX:
            def get_post(self, post_id):
                nonlocal calls
                calls += 1
                return {"id": post_id, "text": "fresh"}

        store = cache.CachedReads(FakeX(), cache.Ttl())  # type: ignore[arg-type]
        try:
            store._write("post:99", "post", {"id": "99", "text": "old"})  # noqa: SLF001
            with mock.patch("json.loads", side_effect=RecursionError("too deep")) as loads:
                got = store.get_post("99")
            self.assertGreaterEqual(loads.call_count, 1)
            self.assertEqual(calls, 1)
            self.assertEqual(got, {"id": "99", "text": "fresh"})
        finally:
            store.close()

        closed_called = False
        orig_close = cache.CachedReads.close

        def spy_close(self_inner):
            nonlocal closed_called
            closed_called = True
            orig_close(self_inner)

        with mock.patch.object(cache.CachedReads, "close", spy_close):
            cache.remember([{"id": "55", "text": "hi"}, "not-a-dict"])  # type: ignore[list-item]
        self.assertTrue(closed_called)


if __name__ == "__main__":
    unittest.main()
