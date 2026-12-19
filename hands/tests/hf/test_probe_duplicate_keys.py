import io, sys, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.hf import probe  # noqa: E402

class HfProbeDuplicateKeyTest(unittest.TestCase):
    def test_an_ask_that_names_prompts_twice_is_refused(self):
        ask = io.StringIO('{"prompts": ["first"], "prompts": ["last"]}')
        with mock.patch.object(sys, "stdin", ask):
            with self.assertRaises(ValueError):
                probe.main(["probe.py", "staged"])

if __name__ == "__main__":
    unittest.main()
