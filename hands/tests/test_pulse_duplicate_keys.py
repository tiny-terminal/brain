import sys, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))
import os, tempfile
import pulse  # noqa: E402
from teeny_hands import hand  # noqa: E402

class DuplicateKeyTest(unittest.TestCase):
    def test_a_beat_line_that_names_kind_twice_is_not_counted(self):
        # A plain json load keeps the last duplicate: a failed beat
        # naming kind twice read as its last, quiet kind.
        with tempfile.TemporaryDirectory() as tmp:
            tick = Path(tmp, "tick"); tick.mkdir()
            (tick / "runs.jsonl").write_text(
                '{"at": "2026-12-13T00:00:00Z", "kind": "failed", "kind": "quiet", "error": "x"}\n'
                '{"at": "2026-12-13T01:00:00Z", "kind": "failed", "error": "y"}\n')
            old = hand.state_dir
            hand.state_dir = lambda: Path(tmp)
            try:
                got = pulse._tick_failures(0)
            finally:
                hand.state_dir = old
            self.assertEqual(got["failed"], 1)
            self.assertEqual(got["last_error"], "y")

if __name__ == "__main__":
    unittest.main()
