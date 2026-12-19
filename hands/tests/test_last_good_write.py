"""bin/lib/last_good.py: writing state/last-good (and the fallback record).

The write goes through a fresh file renamed over the record. It must
never go through a name something else can plant in state/: a link
left at the old predictable `last-good.tmp` would be written through
(emptying whatever it names) and then renamed onto `last-good`
itself, so the boot record would be a link to a file outside state/.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import last_good  # noqa: E402


class Write(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.state = self.root / "state"
        self.state.mkdir()
        self.outside = self.root / "outside.txt"
        self.outside.write_text("not mine to empty\n", encoding="utf-8")

    def test_writes_the_record_and_leaves_no_tmp(self):
        last_good._write(self.state / "last-good", {"commit": "abc", "gen": None})
        self.assertEqual(
            json.loads((self.state / "last-good").read_text(encoding="utf-8")),
            {"commit": "abc", "gen": None})
        self.assertEqual([p.name for p in self.state.iterdir()], ["last-good"])

    def test_a_link_at_the_tmp_name_is_not_written_through(self):
        (self.state / "last-good.tmp").symlink_to(self.outside)
        last_good._write(self.state / "last-good", {"commit": "abc"})
        # The file the link names keeps its contents, and the record is
        # a plain file of mine, not the link renamed onto it.
        self.assertEqual(self.outside.read_text(encoding="utf-8"), "not mine to empty\n")
        self.assertFalse((self.state / "last-good").is_symlink())
        self.assertEqual(
            json.loads((self.state / "last-good").read_text(encoding="utf-8")),
            {"commit": "abc"})

    def test_a_link_at_the_record_is_replaced_not_followed(self):
        (self.state / "spine-fallback.json").symlink_to(self.outside)
        last_good._write(self.state / "spine-fallback.json", {"to": "abc"})
        self.assertEqual(self.outside.read_text(encoding="utf-8"), "not mine to empty\n")
        self.assertFalse((self.state / "spine-fallback.json").is_symlink())
        self.assertEqual(
            json.loads((self.state / "spine-fallback.json").read_text(encoding="utf-8")),
            {"to": "abc"})


if __name__ == "__main__":
    unittest.main()
