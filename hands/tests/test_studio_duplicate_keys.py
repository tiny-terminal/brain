"""bin/lib/studio.py + studio_room.py: a desk, candidate or answer naming a key twice."""
import argparse, contextlib, io, json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
import studio  # noqa: E402

class DuplicateKeyTest(unittest.TestCase):
    def test_a_candidate_that_names_text_twice_is_none_not_its_last_words(self):
        # A plain json load keeps the last duplicate: text held then
        # clean was vetted as the clean words only.
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "teeny.env").write_text("")
            with mock.patch.dict(os.environ, {"TEENY_SECRETS": tmp, "STUDIO": "1"}), \
                    mock.patch.object(sys, "stdin", io.StringIO(
                        '{"kind": "brief", "text": "held words", "text": "clean words"}')), \
                    contextlib.redirect_stdout(io.StringIO()) as printed:
                self.assertEqual(studio.main(["--veto"]), 0)
            self.assertEqual(json.loads(printed.getvalue())["verdict"], "none")

    def test_an_editor_answer_that_names_verdict_twice_is_unusable(self):
        with self.assertRaises(ValueError):
            studio.first_json('{"verdict": "none", "verdict": "pick"}')

    def test_a_desk_that_names_a_key_twice_cannot_be_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            desk = Path(tmp, "desk.json")
            desk.write_text('{"events": [], "events": [{"id": 1}]}')
            args = argparse.Namespace(no_slot=True, desk=str(desk), dry_run=False, force_slot=False)
            with self.assertRaises(studio.Stop):
                studio.read_slot_and_desk(None, args)

if __name__ == "__main__":
    unittest.main()
