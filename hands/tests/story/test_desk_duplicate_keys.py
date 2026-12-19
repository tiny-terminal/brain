import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import tempfile
from unittest import mock
from teeny_hands.story import desk  # noqa: E402

class StoryDeskDuplicateKeyTest(unittest.TestCase):
    def test_a_health_file_that_names_failures_twice_is_unreadable(self):
        # A plain json load keeps the last duplicate: no failures, then
        # one failure read as an outage still going on.
        self.assertEqual(desk._payload({"payload": '{"issue": 1, "issue": 2}'}), {})
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "health.json").write_text(
                '{"failures": [], "failures": ["core"], "first_failed_at": 10}')
            with mock.patch.object(desk.hand, "state_dir", lambda: folder):
                with self.assertRaises(desk.Missing):
                    desk.health_now()

if __name__ == "__main__":
    unittest.main()
