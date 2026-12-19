import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.x402 import fund  # noqa: E402

class FundHeldPlainTest(unittest.TestCase):
    def test_a_held_balance_is_plain_atomic_units_only(self):
        balance = {"usdc": {"raw": "1000000"}}
        self.assertEqual(fund._held(balance, "solana", "USDC"), 1000000)
        for bad in ("1_0", "1.9", 1.9, True, "-5", -5, "9" * 5000, None):
            self.assertIsNone(fund._held({"usdc": {"raw": bad}}, "solana", "USDC"), repr(bad))

if __name__ == "__main__":
    unittest.main()
