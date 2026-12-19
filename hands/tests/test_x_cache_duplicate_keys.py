import sys, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))
from unittest import mock
from teeny_hands.x import cache  # noqa: E402

class _FakeConn:
    def execute(self, *args):
        return self
    def fetchone(self):
        return ('{"text": "first", "text": "second"}',)

class XCacheDuplicateKeyTest(unittest.TestCase):
    def test_a_cached_answer_that_names_a_key_twice_is_a_miss(self):
        # A plain json load keeps the last duplicate: the first text
        # vanished and only the second would be served.
        reads = cache.CachedReads(None)
        with mock.patch.object(reads, "_store", lambda: _FakeConn()):
            self.assertIs(reads._read("post:1"), cache._MISS)


if __name__ == "__main__":
    unittest.main()
