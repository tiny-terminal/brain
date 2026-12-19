"""bin/lib/cycle_beat.py: a heartbeat naming at twice."""
import os, sys, tempfile, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
import cycle_beat  # noqa: E402

class DuplicateKeyTest(unittest.TestCase):
    def test_a_heartbeat_that_names_at_twice_is_no_heartbeat_not_its_freshest_time(self):
        # A plain json load keeps the last duplicate: at stale then
        # fresh read as fresh, so a stopped cron never alarmed.
        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("TEENY_STATE")
            os.environ["TEENY_STATE"] = tmp
            try:
                path = cycle_beat.path(True)
                path.parent.mkdir(parents=True)
                path.write_text('{"at": "2026-12-01T00:00:00Z", "at": "2026-12-13T09:00:00Z"}')
                self.assertIsNone(cycle_beat.read_at(True))
                path.write_text('{"at": "2026-12-13T09:00:00Z"}')
                self.assertIsNotNone(cycle_beat.read_at(True))
            finally:
                if old is None: os.environ.pop("TEENY_STATE", None)
                else: os.environ["TEENY_STATE"] = old

if __name__ == "__main__":
    unittest.main()
