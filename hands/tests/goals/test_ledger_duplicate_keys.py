import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.goals import ledger  # noqa: E402

class GoalsLedgerDuplicateKeyTest(unittest.TestCase):
    def test_a_goal_that_names_a_threshold_twice_is_unreadable(self):
        # A plain json load keeps the last duplicate: a threshold of
        # ten, then one, judged the goal on the easier number.
        row = {"id": 1, "check_params": '{"at_least": 10, "at_least": 1}',
               "first": 0, "novel": 1}
        with self.assertRaises(ValueError):
            ledger._goal(row)
        row = {"id": 1, "check_params": '{"at_least": 10}', "first": 0,
               "novel": 1, "evidence": '{"count": 3, "count": 12}'}
        with self.assertRaises(ValueError):
            ledger._goal(row)

if __name__ == "__main__":
    unittest.main()
