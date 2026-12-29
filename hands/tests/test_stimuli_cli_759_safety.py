"""Safety regression tests for hands/lib/teeny_hands/stimuli_cli.py."""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from teeny_hands import hand, stimuli_cli


class StimuliCliSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "secrets").mkdir()
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = "1789369200"
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def call_cli(self, *argv: str, stdin_obj=None) -> tuple[int, dict]:
        out = io.StringIO()
        stdin_buf = io.StringIO("" if stdin_obj is None else json.dumps(stdin_obj))
        old_stdin = os.sys.stdin
        os.sys.stdin = stdin_buf
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = stimuli_cli.main(list(argv))
        finally:
            os.sys.stdin = old_stdin
        return code, json.loads(out.getvalue())

    def test_follow_up_rejects_booleans_non_finite_and_null_timestamps(self) -> None:
        ns = stimuli_cli.parser().parse_args(["follow-up"])
        for bad in (
            {"in_hours": True, "about": "check cli"},
            {"in_hours": False, "about": "check cli"},
            {"in_hours": float("nan"), "about": "check cli"},
            {"in_hours": float("inf"), "about": "check cli"},
            {"in_hours": 1e308, "about": "check cli"},
            {"due_at": True, "about": "check cli"},
            {"due_at": None, "about": "check cli"},
            {"due_at": float("nan"), "about": "check cli"},
            {"in_hours": 1, "about": None},
            {"in_hours": 1, "about": "   "},
            {"in_hours": 1, "about": "check", "ref": 123},
        ):
            with self.subTest(body=bad), self.assertRaises(hand.HandError):
                stimuli_cli._follow_up(ns, bad)

        ok = stimuli_cli._follow_up(ns, {"in_hours": 2, "about": "check ana's cli", "ref": "x:1"})
        self.assertIn("id", ok)

    def test_add_close_drop_reject_non_string_coercions(self) -> None:
        ns = stimuli_cli.parser().parse_args(["add"])
        for bad in (
            {"surface": None, "kind": "mention", "ref": "1", "text": "hi"},
            {"surface": "x", "kind": 123, "ref": "1", "text": "hi"},
            {"surface": "x", "kind": "mention", "ref": False, "text": "hi"},
            {"surface": "x", "kind": "mention", "ref": "1", "text": 99},
            {"surface": "x", "kind": "mention", "ref": "1", "text": "hi", "who": 42},
        ):
            with self.subTest(add=bad), self.assertRaises(hand.HandError):
                stimuli_cli._add(ns, bad)

        with self.assertRaises(hand.HandError):
            stimuli_cli._close(ns, {"surface": "   ", "ref": "1"})
        with self.assertRaises(hand.HandError):
            stimuli_cli._drop_follow_up(ns, {"ref": 999})
        with self.assertRaises(hand.HandError):
            stimuli_cli._drop_follow_up(ns, {})

    def test_bounded_flags_reject_unicode_digits_and_underscores(self) -> None:
        for bad in ("١٠", "1_0", "+10"):
            code, payload = self.call_cli("take", "--max", bad)
            self.assertEqual(code, 1)
            self.assertFalse(payload["ok"])


if __name__ == "__main__":
    unittest.main()
