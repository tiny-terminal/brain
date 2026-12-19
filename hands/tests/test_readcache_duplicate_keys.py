"""A cached value that names a key twice is a miss, not its last value
(readcache.py): the store is asked again instead of serving whichever
value happened to be written last."""

from __future__ import annotations

import unittest
from unittest import mock

from teeny_hands import readcache
from teeny_hands.readcache import ReadCache


class _FakeConn:
    def __init__(self, payload: str) -> None:
        self.payload = payload

    def execute(self, *args):
        return self

    def fetchone(self):
        return (self.payload,)

    def close(self) -> None:
        pass


class ReadCacheDuplicateKeyTest(unittest.TestCase):
    def read(self, payload: str):
        cache = ReadCache("probe_cache", "PROBE_KEY", {"item": 60}, "PROBE_CACHE_ENABLED")
        with mock.patch.object(readcache.hand, "open_db", lambda schema: _FakeConn(payload)):
            return cache._read("item:probe")

    def test_a_value_that_names_a_key_twice_is_a_miss(self):
        self.assertIs(self.read('{"ok": false, "ok": true}'), readcache._MISS)

    def test_a_nested_value_that_names_a_key_twice_is_a_miss(self):
        self.assertIs(self.read('{"user": {"id": 1, "id": 2}}'), readcache._MISS)

    def test_a_value_with_no_repeated_key_still_reads(self):
        self.assertEqual(self.read('{"ok": true, "n": 1}'), {"ok": True, "n": 1})


if __name__ == "__main__":
    unittest.main()
