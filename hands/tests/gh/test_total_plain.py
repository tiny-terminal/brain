"""A comment total is a plain non-negative count."""

import unittest

from teeny_hands.gh import reads


class TotalPlainTest(unittest.TestCase):
    def test_a_negative_or_huge_total_is_unknown(self):
        self.assertEqual(reads._total({"totalCount": 3}), 3)
        self.assertEqual(reads._total({"totalCount": 0}), 0)
        self.assertIsNone(reads._total({"totalCount": -1}))
        self.assertIsNone(reads._total({"totalCount": 10**400}))
        self.assertIsNone(reads._total({"totalCount": True}))
        self.assertIsNone(reads._total({}))


if __name__ == "__main__":
    unittest.main()
