import os, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands import hand  # noqa: E402
from teeny_hands.x import follows  # noqa: E402

class FollowsFiniteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = os.environ.get("TEENY_ROOT")
        os.environ["TEENY_ROOT"] = self.tmp.name
        hand._ENV_CACHE = None

    def tearDown(self):
        if self.old is None:
            os.environ.pop("TEENY_ROOT", None)
        else:
            os.environ["TEENY_ROOT"] = self.old
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_a_follow_event_is_recorded_only_at_a_finite_time(self):
        event = lambda at, **kw: {"kind": follows.FOLLOW, "userId": "7", "at": at, **kw}
        self.assertEqual(follows.record([event(float("inf"))]), {"stale": 1})
        self.assertEqual(follows.record([event(float("nan"))]), {"stale": 1})
        self.assertEqual(follows.record([{"kind": follows.FOLLOW, "userId": "7"}]), {"stale": 1})
        self.assertEqual(follows.record([event(1000.0, followers=-5)]), {"followed": 1})
        self.assertEqual(follows.follow_state(["7"]), {"7": True})
        # A later unfollow still moves the row: the infinite time did not poison it.
        unfollow = {"kind": follows.UNFOLLOW, "userId": "7", "at": 2000.0, "followers": 10**400}
        self.assertEqual(follows.record([unfollow]), {"unfollowed": 1})
        self.assertEqual(follows.follow_state(["7"]), {"7": False})

if __name__ == "__main__":
    unittest.main()
