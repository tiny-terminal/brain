"""Safety regression tests for hands/lib/teeny_hands/xpost.py."""
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from teeny_hands import hand, xpost


class XPost761SafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "hands").mkdir()
        (self.root / "hands" / "x").write_text("#!/bin/sh\n", encoding="utf-8")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_refused_payload_with_reason_key_preserves_detail_without_type_error(self) -> None:
        fake = subprocess.CompletedProcess(
            args=["hands/x", "post"],
            returncode=2,
            stdout='{"ok": false, "refused": "guard held it", "rule": "guard", "reason": "lexicon"}\n',
            stderr="",
        )
        with mock.patch.object(xpost.subprocess, "run", return_value=fake):
            with self.assertRaises(hand.Refused) as ctx:
                xpost.post("hello world", "first:boot")
        self.assertIn("guard held it", ctx.exception.reason)
        self.assertEqual(ctx.exception.detail, {"rule": "guard", "reason": "lexicon"})

    def test_non_object_json_output_raises_hand_error_instead_of_attribute_error(self) -> None:
        for stdout in ("[]\n", "123\n", '"str"\n', "null\n"):
            fake = subprocess.CompletedProcess(args=["hands/x", "post"], returncode=0, stdout=stdout, stderr="")
            with self.subTest(stdout=stdout.strip()), mock.patch.object(xpost.subprocess, "run", return_value=fake):
                with self.assertRaises(hand.HandError):
                    xpost.post("hello world", "first:boot")

    def test_rejects_blank_nul_or_surrogate_inputs_before_spawning_subprocess(self) -> None:
        with mock.patch.object(xpost.subprocess, "run") as m_run:
            for bad_text, bad_anchor in (
                ("", "first:boot"),
                ("   ", "first:boot"),
                ("hi\ud800", "first:boot"),
                ("hi\x00", "first:boot"),
                ("hello", ""),
                ("hello", "anchor\ud800"),
                (None, "first:boot"),
            ):
                with self.subTest(text=repr(bad_text), anchor=repr(bad_anchor)):
                    with self.assertRaises(hand.HandError):
                        xpost.post(bad_text, bad_anchor)  # type: ignore[arg-type]
            m_run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
