import sys, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))
import os, tempfile
import scoreboard  # noqa: E402

class DuplicateKeyTest(unittest.TestCase):
    def test_a_wallet_answer_that_names_sol_twice_is_unreadable(self):
        # A plain json load keeps the last duplicate: the first balance
        # vanished and the second was shown as true right now.
        with tempfile.TemporaryDirectory() as tmp:
            wallet = Path(tmp, "wallet")
            wallet.write_text("#!/bin/sh\n"
                              "echo '{\"sol\": {\"display\": \"9\"},"
                              " \"sol\": {\"display\": \"1\"}}'\n")
            wallet.chmod(0o755)
            old = os.environ.get("TEENY_HANDS")
            os.environ["TEENY_HANDS"] = tmp
            try:
                lines = scoreboard.balances()
            finally:
                if old is None:
                    del os.environ["TEENY_HANDS"]
                else:
                    os.environ["TEENY_HANDS"] = old
            self.assertTrue(lines[0].startswith("wallet: could not be read"), lines)

if __name__ == "__main__":
    unittest.main()
