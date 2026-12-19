"""bin/lib/outcomes.py: how an intent ended, in words that cannot be
read as "it landed" when it did not."""

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import outcomes  # noqa: E402


class OutcomesTests(unittest.TestCase):
    def test_a_dry_run_is_only_the_boolean_my_hand_sent(self):
        # A hand that rehearsed says so with a boolean. A word that
        # merely reads as true ("false", "no") is not that word: the
        # send it describes went out, and my journal must not say
        # "not sent" about a send that landed.
        self.assertEqual(
            outcomes.status({"status": "done", "result": {"dry_run": True}}),
            "dry run, not sent")
        for word in ("false", "no", 1, [True]):
            self.assertEqual(
                outcomes.status({"status": "done", "result": {"dry_run": word}}),
                "done", word)
        self.assertEqual(
            outcomes.status({"status": "done", "result": {}}), "done")


if __name__ == "__main__":
    unittest.main()
