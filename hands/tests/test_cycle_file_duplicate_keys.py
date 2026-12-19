import sys, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))
import tempfile
import cycle_file  # noqa: E402

class CycleFileDuplicateKeyTest(unittest.TestCase):
    def test_a_verdict_that_names_text_twice_is_held(self):
        # A plain json load keeps the last duplicate: the held text
        # vanished and only the second text was published.
        layers = cycle_file.Layers(REPO, REPO / "hands.db")
        layers.guard_argv = lambda: [sys.executable, "-c",
                                     "print('{\"text\": \"held\", \"text\": \"publish\"}')"]
        text, why = layers.guard("anything")
        self.assertIsNone(text)
        calls = []
        with self.assertRaises(ValueError):
            cycle_file.ensure_milestone(
                lambda args: calls.append(args) or '[{"title": "a", "title": "b"}]',
                "tiny-terminal/brain", "b")
        self.assertEqual(len(calls), 1)  # the read only; nothing created


if __name__ == "__main__":
    unittest.main()
