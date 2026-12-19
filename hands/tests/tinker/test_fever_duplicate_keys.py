import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import json as json_module
import tempfile
from unittest import mock
from teeny_hands.tinker import fever  # noqa: E402

class TinkerFeverDuplicateKeyTest(unittest.TestCase):
    def test_a_saved_page_that_names_a_heading_twice_is_no_page(self):
        # A plain json load keeps the last duplicate: the second line
        # for one heading read as the line I wrote that day.
        key = json_module.dumps(fever.OBSESSION)
        raw = "{%s: %s, %s: %s}" % (
            key, json_module.dumps("the first line I wrote that day, kept"),
            key, json_module.dumps("the second line, which never was mine"))
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            done = folder / "2026-12-13.json"
            done.write_text(raw)
            self.assertEqual(fever._saved(done), {})
            with mock.patch.object(fever, "_folder", lambda: folder):
                self.assertIsNone(fever._last_obsession())

if __name__ == "__main__":
    unittest.main()
