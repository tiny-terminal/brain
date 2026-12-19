"""A call number too large to write down is refused, not a crash."""

import unittest

from teeny_hands import hand
from teeny_hands.call import request


class PlainIntTest(unittest.TestCase):
    def test_a_huge_query_or_body_int_is_refused_by_name(self):
        ok = request.parse({"service": "moltbook", "method": "GET", "path": "/posts", "query": {"n": 10**18}})
        self.assertEqual(ok.query, (("n", str(10**18)),))
        with self.assertRaises(hand.Refused):
            request.parse({"service": "moltbook", "method": "GET", "path": "/posts", "query": {"n": 10**5000}})
        with self.assertRaises(hand.Refused):
            request.parse({"service": "moltbook", "method": "POST", "path": "/posts", "body": {"n": 10**5000}})


if __name__ == "__main__":
    unittest.main()
