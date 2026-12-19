import sys, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))
import evolve_outcomes  # noqa: E402

class DuplicateKeyTest(unittest.TestCase):
    def test_a_judge_answer_that_names_verdict_twice_is_unusable(self):
        # A plain json load keeps the last duplicate: hurt then worked
        # recorded worked as the judge's verdict.
        self.assertIsNone(evolve_outcomes._judged_answer(
            '{"verdict": "hurt", "verdict": "worked", "why": "moved"}'))
        self.assertEqual(evolve_outcomes._judged_answer(
            '{"verdict": "hurt", "why": "moved"}'), ("hurt", "moved"))

if __name__ == "__main__":
    unittest.main()
