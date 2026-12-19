import sys, unittest
from decimal import Decimal
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.moltbook import model_read  # noqa: E402

class ModelReadPlainDecimalTest(unittest.TestCase):
    def test_a_model_number_is_plain_decimal_only(self):
        self.assertEqual(model_read._number("23"), Decimal(23))
        self.assertEqual(model_read._number(7), Decimal(7))
        self.assertEqual(model_read._number("2.50"), Decimal("2.50"))
        for bad in ("1e2", "1_0", "+5", "nan", "inf", "0x10", "", 1e20, float("inf"), True, None):
            self.assertIsNone(model_read._number(bad), repr(bad))

if __name__ == "__main__":
    unittest.main()
