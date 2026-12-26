"""Safety tests for hands/lib/teeny_hands/hn/{reads,inbox,watch}.py."""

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
from teeny_hands.hn import inbox, reads, watch  # noqa: E402

T0 = 1_789_369_200.0


class FakeHnApi:
    def __init__(self, routes: dict[str, object]) -> None:
        self.routes = routes
        self.paths: list[str] = []

    def call(self, method: str, path: str, params=None, auth: bool = False):
        self.paths.append(path)
        return self.routes.get(path)


class HnSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("HN_USERNAME=teeny\nHN_CACHE_ENABLED=0\nSAFETY_JUDGE=0\n", encoding="utf-8")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_unvalidated_kid_cannot_traverse_path_and_non_list_kids_do_not_crash(self) -> None:
        api = FakeHnApi({
            "/user/teeny.json": {"id": "teeny", "submitted": [30, 25, 20, None, True, "../etc"]},
            "/item/30.json": {"id": 30, "type": "story", "by": "teeny", "time": float("nan"), "kids": []},
            "/item/25.json": {"id": 25, "type": "story", "by": "teeny", "time": 10**400, "kids": []},
            "/item/20.json": {"id": 20, "type": "story", "by": "teeny", "time": T0 - 60, "kids": ["../user/pg", True, 21]},
            "/item/21.json": {"id": 21, "type": "comment", "by": "alice", "time": 10**400, "text": "hello", "kids": 123},
        })
        got_user = reads.user("teeny", api)
        self.assertEqual(got_user["user"]["recent"], [30, 25, 20])
        got_scan = inbox.scan(days=7, max_items=5, api=api)
        self.assertNotIn("/item/../user/pg.json", api.paths)
        self.assertEqual(got_scan["own"], 1)

    def test_infinite_comment_timestamp_does_not_poison_watch_last_seen_and_hit_handles_unicode_digits(self) -> None:
        conn = watch.db()
        try:
            conn.execute(
                "INSERT INTO hn_watch (item_id, title, note, added_at, last_seen) VALUES (50, 'T', '', ?, ?)",
                (T0 - 100, T0 - 100),
            )
        finally:
            conn.close()
        api = FakeHnApi({
            "/user/teeny.json": {"id": "teeny", "submitted": []},
            "/item/50.json": {"id": 50, "type": "story", "by": "bob", "time": T0 - 100, "kids": [51]},
            "/item/51.json": {"id": 51, "type": "comment", "by": "carol", "parent": 50, "time": float("inf"), "text": "hi"},
        })
        inbox.scan(days=7, max_items=5, api=api)
        active = watch.active()
        self.assertEqual(active[0]["last_seen"], T0 - 100)
        self.assertEqual(reads._hit({"objectID": "²"})["id"], "²")  # noqa: SLF001


if __name__ == "__main__":
    unittest.main()
