"""A figure's kept lookup note (media/figures.py): only a note I could have
written is read back. Anything else is a miss and I look the name up again,
never a crash, a path outside the figures folder, or a cache that cannot
expire."""

import json
import os
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "lib"))

from teeny_hands import hand  # noqa: E402
from teeny_hands.media import figures  # noqa: E402

T0 = 1_789_369_200.0  # 2026-09-14T07:00:00Z
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


class FiguresCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        hand._ENV_CACHE = None
        self._get = figures._get
        self.lookups = []

        def offline(url, limit, timeout=30.0):
            self.lookups.append(url)
            raise urllib.error.URLError("offline fake")

        figures._get = offline

    def tearDown(self):
        figures._get = self._get
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def plant(self, name, note):
        folder = figures._folder()
        key = figures._key(" ".join(name.split())[: figures.MAX_NAME])
        (folder / f"{key}.json").write_text(json.dumps(note))
        return folder, key

    def test_a_kept_note_i_could_have_written_is_still_read_back(self):
        self.plant("Sam Altman", {"at": T0, "name": "Sam Altman", "why": "is not a person"})
        self.assertEqual(figures.portrait("Sam Altman"),
                         {"name": "Sam Altman", "why": "is not a person"})
        # The photo file is named for the lookup key, as portrait() writes it.
        folder = figures._folder()
        key = figures._key("Ann Lee")
        note = {"at": T0, "name": "Ann Lee", "title": "Ann Lee", "file": f"{key}.png"}
        (folder / f"{key}.json").write_text(json.dumps(note))
        (folder / f"{key}.png").write_bytes(PNG)
        found = figures.portrait("Ann Lee")
        self.assertEqual(found["path"], folder / f"{key}.png")
        self.assertEqual(self.lookups, [])

    def test_a_note_with_a_time_that_is_no_number_is_a_miss_not_a_crash(self):
        self.plant("Crash Case", {"at": "soon", "name": "Crash Case", "why": "is not a person"})
        found = figures.portrait("Crash Case")
        self.assertTrue(found["why"].startswith("lookup failed"), found)
        self.assertTrue(self.lookups)

    def test_a_deeply_nested_note_is_a_miss_not_a_crash(self):
        folder = figures._folder()
        key = figures._key("Nested Case")
        (folder / f"{key}.json").write_text("[" * 10000 + "0" + "]" * 10000)
        found = figures.portrait("Nested Case")
        self.assertTrue(found["why"].startswith("lookup failed"), found)
        self.assertTrue(self.lookups)

    def test_a_note_dated_ahead_of_now_is_a_miss_not_a_cache_that_never_expires(self):
        self.plant("Future Case", {"at": T0 + 10 * 365 * 86400, "name": "Future Case",
                                   "why": "is not a person"})
        found = figures.portrait("Future Case")
        self.assertTrue(found["why"].startswith("lookup failed"), found)

    def test_a_note_with_an_oversized_integer_time_is_a_miss_not_a_crash(self):
        for at in (10**400, -(10**400)):
            with self.subTest(at=at):
                self.lookups.clear()
                self.plant("Huge Case", {"at": at, "name": "Huge Case",
                                         "why": "is not a person"})
                found = figures.portrait("Huge Case")
                self.assertTrue(found["why"].startswith("lookup failed"), found)
                self.assertTrue(self.lookups)

    def test_a_photo_that_is_a_link_out_of_the_folder_is_a_miss(self):
        outside = self.root / "outside.png"
        outside.write_bytes(PNG)
        folder = figures._folder()
        key = figures._key("Link Case")
        note = {"at": T0, "name": "Link Case", "title": "Link Case",
                "file": f"{key}.png"}
        (folder / f"{key}.json").write_text(json.dumps(note))
        (folder / f"{key}.png").symlink_to(outside)
        found = figures.portrait("Link Case")
        self.assertNotIn("path", found)
        self.assertTrue(found["why"].startswith("lookup failed"), found)

    def test_a_note_that_is_a_link_out_of_the_folder_is_never_followed(self):
        victim = self.root / "victim.json"
        victim.write_text(json.dumps({"at": T0, "name": "Note Link",
                                      "why": "is not a person"}))
        folder = figures._folder()
        key = figures._key("Note Link")
        (folder / f"{key}.json").symlink_to(victim)
        found = figures.portrait("Note Link")
        # The linked note is not read back, and the failed lookup's miss
        # does not overwrite the link's target.
        self.assertTrue(found["why"].startswith("lookup failed"), found)
        self.assertEqual(json.loads(victim.read_text())["why"], "is not a person")

    def test_a_note_naming_a_file_outside_the_figures_folder_is_a_miss(self):
        outside = self.root / "outside.png"
        outside.write_bytes(PNG)
        for file in (str(outside), "../../../outside.png", "/etc/hostname", 7):
            with self.subTest(file=file):
                self.lookups.clear()
                self.plant("Escape Case", {"at": T0, "name": "Escape Case",
                                           "title": "Escape Case", "file": file})
                found = figures.portrait("Escape Case")
                self.assertNotIn("path", found)
                self.assertTrue(found["why"].startswith("lookup failed"), found)


if __name__ == "__main__":
    unittest.main()
