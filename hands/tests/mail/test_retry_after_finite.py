import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.mail import actions  # noqa: E402
from teeny_hands.rest import RestError  # noqa: E402

class MailRetryAfterFiniteTest(unittest.TestCase):
    def test_a_429_wait_is_finite_and_capped(self):
        self.assertEqual(actions._rate_limited(RestError("slow", 429, 5)).detail["wait_seconds"], 6)
        self.assertEqual(actions._rate_limited(RestError("slow", 429, 10**9)).detail["wait_seconds"], 86_400)
        self.assertEqual(actions._rate_limited(RestError("slow", 429, -10)).detail["wait_seconds"], 0)
        for bad in (float("inf"), float("nan")):
            detail = actions._rate_limited(RestError("slow", 429, bad)).detail
            self.assertEqual(detail["rule"], "rate_limit")
            self.assertNotIn("wait_seconds", detail)

if __name__ == "__main__":
    unittest.main()
