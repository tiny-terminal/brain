import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import tempfile
from unittest import mock
from teeny_hands.media import films  # noqa: E402

class MediaFilmsDuplicateKeyTest(unittest.TestCase):
    def test_a_manifest_that_names_status_twice_is_unreadable(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "manifest.json").write_text(
                '{"id": 1, "status": "done", "status": "making"}')
            with mock.patch.object(films, "folder", lambda film_id: folder):
                with self.assertRaises(films.hand.HandError):
                    films.load(1)

if __name__ == "__main__":
    unittest.main()
