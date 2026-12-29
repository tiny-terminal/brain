"""Safety tests for hands/lib/teeny_hands/mind_home.py."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands import hand, mind_home  # noqa: E402

T0 = 1_789_369_200.0


class MindHomeSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("SAFETY_JUDGE=0\n", encoding="utf-8")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_nul_bytes_and_invalid_names_raise_home_error_or_return_none(self) -> None:
        for bad_part in ("notes\x00evil", "../escape", "a/b"):
            with self.subTest(part=bad_part), self.assertRaises(mind_home.HomeError):
                mind_home.ensure(bad_part)
            self.assertEqual(mind_home.names((bad_part,)), [])
            self.assertIsNone(mind_home.head((bad_part,), "note.md"))

        for bad_name in ("file\x00.md", "a/b.md", ".."):
            with self.subTest(name=bad_name), self.assertRaises(mind_home.HomeError):
                mind_home.write(("notes",), bad_name, "hi")
            with self.subTest(move_name=bad_name), self.assertRaises(mind_home.HomeError):
                mind_home.move(("notes",), ("done",), bad_name)
            self.assertIsNone(mind_home.head(("notes",), bad_name))

    def test_write_scrubs_surrogates_and_head_bounds_most(self) -> None:
        written = mind_home.write(("notes",), "item.md", "hello\ud800world")
        self.assertTrue(written.is_file())
        self.assertEqual(written.read_text(encoding="utf-8"), "hello?world")
        self.assertEqual(mind_home.head(("notes",), "item.md"), "hello?world")
        self.assertEqual(mind_home.head(("notes",), "item.md", most=5), "hello")
        self.assertEqual(mind_home.head(("notes",), "item.md", most=0), "")
        for bad_most in (-1, True, False, "10"):
            with self.subTest(most=bad_most):
                self.assertIsNone(mind_home.head(("notes",), "item.md", most=bad_most))  # type: ignore[arg-type]

    def test_prune_rejects_empty_suffix_and_ignores_concurrent_vanished_files(self) -> None:
        mind_home.write(("notes",), "keep.md", "keep")
        mind_home.write(("notes",), "old.tmp", "drop")
        with self.assertRaises(mind_home.HomeError):
            mind_home.prune(("notes",), set(), "")

        real_unlink = os.unlink

        def vanishing_unlink(path, *args, **kwargs):
            if path == "old.tmp":
                real_unlink(path, *args, **kwargs)
                raise FileNotFoundError(2, "No such file or directory", path)
            return real_unlink(path, *args, **kwargs)

        with mock.patch("os.unlink", side_effect=vanishing_unlink):
            removed = mind_home.prune(("notes",), set(), ".tmp")
        self.assertEqual(removed, [])
        self.assertEqual(mind_home.names(("notes",)), ["keep.md"])

        mind_home.write(("notes",), "gone_before_stat.tmp", "drop1")
        mind_home.write(("notes",), "stays_to_unlink.tmp", "drop2")
        real_stat = os.stat

        def vanishing_stat(path, *args, **kwargs):
            if path == "gone_before_stat.tmp":
                real_unlink(path, dir_fd=kwargs.get("dir_fd"))
                raise FileNotFoundError(2, "No such file or directory", path)
            return real_stat(path, *args, **kwargs)

        with mock.patch("os.stat", side_effect=vanishing_stat):
            removed_after_stat_race = mind_home.prune(("notes",), set(), ".tmp")
        self.assertEqual(removed_after_stat_race, ["stays_to_unlink.tmp"])
        self.assertEqual(mind_home.names(("notes",)), ["keep.md"])


if __name__ == "__main__":
    unittest.main()
