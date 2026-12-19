import argparse, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from teeny_hands.lore import cli  # noqa: E402

class LoreCliPlainDigitsTest(unittest.TestCase):
    def test_days_is_plain_digits_only(self):
        self.assertEqual(cli._days("7"), 7)
        self.assertEqual(cli._days("07"), 7)
        for bad in ("1_0", "+7", " 7", "\u0667", "9" * 5000, "0", "15", ""):
            with self.assertRaises(argparse.ArgumentTypeError, msg=bad[:20]):
                cli._days(bad)

if __name__ == "__main__":
    unittest.main()
