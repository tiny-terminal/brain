"""bin/lib/backroom.py: a distiller, sparks or provider answer naming a key twice."""
import sys, tempfile, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
import backroom  # noqa: E402

class DuplicateKeyTest(unittest.TestCase):
    def test_a_distiller_that_names_pick_twice_is_unusable_not_its_last_concept(self):
        # A plain raw_decode keeps the last duplicate: pick 1 then 0
        # finished concept 0 as if it were the only pick named.
        with self.assertRaises(backroom.BackroomError):
            backroom.first_json('{"concepts": [{"title": "a"}, {"title": "b"}], "pick": 1, "pick": 0,'
                                ' "piece": {"text": "x"}}')

    def test_sparks_that_name_ok_twice_are_unreadable_not_a_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            chan = Path(tmp, "hands", "chan")
            chan.parent.mkdir(parents=True)
            chan.write_text("#!/bin/sh\necho '{\"ok\": false, \"ok\": true, \"sparks\": []}'\n")
            chan.chmod(0o755)
            with self.assertRaises(backroom.BackroomError):
                backroom.chan_sparks(Path(tmp), {})(1, "seed")

if __name__ == "__main__":
    unittest.main()
