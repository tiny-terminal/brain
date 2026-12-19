import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.moltbook import reads  # noqa: E402

class AuthorNumberTest(unittest.TestCase):
    def test_an_author_count_is_a_finite_whole_number(self):
        post = lambda v: {"author": {"karma": v}}
        self.assertEqual(reads._author_number(post(40), "karma"), 40)
        self.assertEqual(reads._author_number(post(40.0), "karma"), 40)
        for bad in (float("inf"), float("-inf"), float("nan"), 40.9, -5, True, "40", 10**13, 10**400):
            self.assertIsNone(reads._author_number(post(bad), "karma"), bad)
        # A bad first spelling does not hide a readable second one.
        both = {"author": {"followerCount": float("inf"), "follower_count": 31}}
        self.assertEqual(reads._author_number(both, "followerCount", "follower_count"), 31)

if __name__ == "__main__":
    unittest.main()
