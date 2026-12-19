import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.surplus import sweep  # noqa: E402

class SurplusHeldPlainTest(unittest.TestCase):
    def test_a_held_balance_is_plain_atomic_units_only(self):
        balance = {"evm": {"networks": {"base": {"usdc": {"raw": "1000000"}}}}}
        self.assertEqual(sweep._held(balance, "base", "USDC"), 1000000)
        for bad in ("1_0", "1.9", 1.9, True, "-5", -5, "9" * 5000, None):
            bad_balance = {"evm": {"networks": {"base": {"usdc": {"raw": bad}}}}}
            self.assertIsNone(sweep._held(bad_balance, "base", "USDC"), repr(bad))

if __name__ == "__main__":
    unittest.main()
