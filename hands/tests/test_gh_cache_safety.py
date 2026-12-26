"""Safety tests for hands/lib/teeny_hands/gh/cache.py fail-open guarantees."""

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
from teeny_hands.gh import cache  # noqa: E402

T0 = 1_789_369_200.0


class GhCacheSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("GITHUB_TOKEN=ghp_test\n", encoding="utf-8")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_dict_parts_with_different_insertion_order_share_cache_key(self) -> None:
        calls = 0

        def fetch():
            nonlocal calls
            calls += 1
            return {"ok": True}

        a = cache.cached("repo", ({"a": 1, "b": 2},), fetch)
        b = cache.cached("repo", ({"b": 2, "a": 1},), fetch)
        self.assertEqual((a, b, calls), ({"ok": True}, {"ok": True}, 1))

    def test_unknown_kind_and_lone_surrogate_values_degrade_to_miss_without_crashing(self) -> None:
        self.assertEqual(cache.cached("unknown-kind", ("x",), lambda: {"v": 1}), {"v": 1})
        bad = {"title": "lone-\ud800-surrogate"}
        self.assertEqual(cache.cached("repo", ("r1",), lambda: bad), bad)

    def test_deeply_nested_corrupt_cache_row_degrades_to_miss(self) -> None:
        cache._write(cache._key("repo", ("r2",)), "repo", {"fresh": False})  # noqa: SLF001
        with mock.patch("teeny_hands.gh.cache.json.loads", side_effect=RecursionError("too deep")) as patched_loads:
            got = cache.cached("repo", ("r2",), lambda: {"fresh": True})
        patched_loads.assert_called_once()
        self.assertEqual(got, {"fresh": True})


if __name__ == "__main__":
    unittest.main()
