import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))

class TelegramRetryAfterFiniteTest(unittest.TestCase):
    def test_a_telegram_429_wait_is_finite_and_capped(self):
        from teeny_hands.telegram import actions
        from teeny_hands.rest import RestError
        self.assertEqual(actions._wait_detail(RestError("slow", 429, 5)), {"wait_seconds": 6})
        self.assertEqual(actions._wait_detail(RestError("slow", 429, 10**9)), {"wait_seconds": 86_400})
        self.assertEqual(actions._wait_detail(RestError("slow", 429, -10)), {"wait_seconds": 0})
        self.assertEqual(actions._wait_detail(RestError("slow", 429, float("inf"))), {})
        self.assertEqual(actions._wait_detail(RestError("slow", 429, float("nan"))), {})

if __name__ == "__main__":
    unittest.main()
