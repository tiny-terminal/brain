import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.gh import notifications  # noqa: E402

class NotificationNumberBoundedTest(unittest.TestCase):
    def test_a_notification_number_is_bounded_plain_digits(self):
        self.assertEqual(notifications._bounded("123"), 123)
        self.assertIsNone(notifications._bounded("9" * 5000))
        self.assertIsNone(notifications._bounded("9" * 19))
        self.assertIsNone(notifications._bounded(None))
        self.assertIsNone(notifications._NUMBER.search("/repos/a/b/pulls/" + "\u0661\u0662"))
        # Distinct overlong ids key distinctly (never a shared None), the
        # same overlong id keys the same, and ordinary ids are unchanged.
        self.assertEqual(notifications._key_part("123"), "123")
        self.assertEqual(notifications._key_part(None), "opened")
        self.assertNotEqual(notifications._key_part("9" * 5000), notifications._key_part("8" * 5000))
        self.assertEqual(notifications._key_part("9" * 5000), notifications._key_part("9" * 5000))
        self.assertNotIn("None", notifications._key_part("9" * 19))

if __name__ == "__main__":
    unittest.main()
