"""Safety tests for hands/lib/teeny_hands/briefs.py."""

from __future__ import annotations

import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands import briefs, hand  # noqa: E402

T0 = 1_789_369_200.0


class BriefsSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("DRY_RUN=0\n", encoding="utf-8")
        self.hands_dir = self.root / "fake_hands"
        self.hands_dir.mkdir()
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        os.environ["TEENY_HANDS"] = str(self.hands_dir)
        os.environ.pop("DRY_RUN", None)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def _write_x(self, script_body: str) -> None:
        x = self.hands_dir / "x"
        x.write_text("#!/bin/sh\n" + script_body + "\n", encoding="utf-8")
        x.chmod(stat.S_IRWXU)

    def test_falsy_non_list_media_ids_are_rejected(self) -> None:
        bid = briefs.add("ship it")["brief"]["id"]
        for bad in ("", 0, False, {}):
            with self.subTest(media_ids=bad), self.assertRaises(hand.HandError):
                briefs.post({"id": bid, "text": "shipped", "media_ids": bad})

    def test_non_dict_or_idless_x_output_raises_hand_error_and_keeps_brief_open(self) -> None:
        bid = briefs.add("ship it")["brief"]["id"]
        for out in ("null", "[]", '"oops"', "", '{"ok": true}', '{"id": []}', '{"id": {}}'):
            self._write_x(f"printf '%s\\n' '{out}'")
            with self.subTest(stdout=out), self.assertRaises(hand.HandError):
                briefs.post({"id": bid, "text": "shipped"})
            self.assertEqual(briefs.next_open()["brief"]["id"], bid)

    def test_missing_x_binary_or_timeout_raises_hand_error_and_keeps_brief_open(self) -> None:
        bid = briefs.add("ship it")["brief"]["id"]
        with self.assertRaises(hand.HandError):
            briefs.post({"id": bid, "text": "shipped"})
        with mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired(cmd=["x", "post"], timeout=300)):
            with self.assertRaises(hand.HandError):
                briefs.post({"id": bid, "text": "shipped"})
        self.assertEqual(briefs.next_open()["brief"]["id"], bid)


if __name__ == "__main__":
    unittest.main()
