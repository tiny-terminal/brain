import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.x import model  # noqa: E402

class ModelCountTest(unittest.TestCase):
    def test_an_x_count_is_a_plain_non_negative_count(self):
        user = model.to_user({"id": "1", "username": "a", "public_metrics": {"followers_count": 40, "following_count": -5, "tweet_count": 10**400}}, "a")
        self.assertEqual(user["followers"], 40)
        self.assertNotIn("following", user)
        self.assertNotIn("posts", user)
        posts = model.to_posts([{"id": "2", "text": "t", "public_metrics": {"like_count": -1, "reply_count": 3, "impression_count": 10**13}}], None)
        self.assertEqual(posts[0]["metrics"]["likes"], 0)
        self.assertEqual(posts[0]["metrics"]["replies"], 3)
        self.assertNotIn("impressions", posts[0]["metrics"])

if __name__ == "__main__":
    unittest.main()
