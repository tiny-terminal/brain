import sys, unittest
from pathlib import Path

EMBRYO = Path(__file__).resolve().parents[2] / "brain" / "skills" / "own-model" / "embryo"
sys.path.insert(0, str(EMBRYO))
import clean  # noqa: E402

class EmbryoLrAtBoundsTest(unittest.TestCase):
    def test_no_negative_rate_and_no_warmup_of_none(self):
        self.assertEqual(clean.lr_at(-5, 100, 1e-4), 0.0)
        self.assertEqual(clean.lr_at(0, 100, 1e-4, warmup=0), 0.0)
        self.assertAlmostEqual(clean.lr_at(1, 100, 1e-4, warmup=0), 1e-4)
        self.assertAlmostEqual(clean.lr_at(100, 100, 1e-4, warmup=0), 1e-5)
        self.assertAlmostEqual(clean.lr_at(15, 100, 1e-4), 5e-5)
        self.assertAlmostEqual(clean.lr_at(100, 100, 1e-4), 1e-5)

if __name__ == "__main__":
    unittest.main()
