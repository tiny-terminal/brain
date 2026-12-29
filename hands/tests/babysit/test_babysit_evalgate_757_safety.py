"""Safety tests for hands/lib/teeny_hands/babysit/evalgate.py (#757)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))

from teeny_hands import hand  # noqa: E402
from teeny_hands.babysit import evalgate  # noqa: E402

HEAD = "a" * 40


class BabysitEvalgateSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text(
            "SAFETY_JUDGE=0\nBABYSIT_EVAL_AFFECTED=1\n",
            encoding="utf-8",
        )
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ.pop("EVAL_HELDOUT_DIR", None)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_verdict_and_write_verdict_validate_head_and_value_types(self) -> None:
        for bad_head in (123, ["a" * 40], True):
            with self.subTest(bad_head=bad_head):
                self.assertIsNone(evalgate.verdict(bad_head))  # type: ignore[arg-type]
                with self.assertRaises(hand.HandError):
                    evalgate.write_verdict(bad_head, {"verdict": "pass"})  # type: ignore[arg-type]

        for bad_val in (None, "pass", ["pass"], {"verdict": "unknown"}):
            with self.subTest(bad_val=bad_val):
                with self.assertRaises(hand.HandError):
                    evalgate.write_verdict(HEAD, bad_val)  # type: ignore[arg-type]

    def test_write_verdict_rejects_nan_and_surrogates_without_leaking_tmp_files(self) -> None:
        for label, payload in (
            ("nan", {"verdict": "pass", "score": float("nan")}),
            ("surrogate", {"verdict": "pass", "note": "\ud800"}),
        ):
            with self.subTest(label=label):
                with self.assertRaises((ValueError, UnicodeEncodeError)):
                    evalgate.write_verdict(HEAD, payload)
                folder = self.root / "state" / evalgate.FOLDER
                leftovers = list(folder.iterdir()) if folder.exists() else []
                self.assertEqual(leftovers, [])

        # When os.replace fails after mkstemp wrote the temp file, the temp file
        # must be unlinked and any existing verdict file must remain untouched.
        evalgate.write_verdict(HEAD, {"verdict": "pass", "note": "original"})
        folder = self.root / "state" / evalgate.FOLDER
        with mock.patch("os.replace", side_effect=OSError("replace failed")):
            with self.assertRaises(OSError):
                evalgate.write_verdict(HEAD, {"verdict": "regressed", "note": "new"})
        self.assertEqual([p.name for p in folder.iterdir()], [f"{HEAD}.json"])
        self.assertEqual(evalgate.verdict(HEAD), {"verdict": "pass", "note": "original"})

    def test_touches_normalizes_dot_and_parent_segments_and_ignores_non_strings(self) -> None:
        for path in ("./brain/playbooks/gm.md", "docs/../brain/playbooks/gm.md", "brain//playbooks/gm.md"):
            with self.subTest(path=path):
                self.assertTrue(evalgate.touches([path]))
        self.assertFalse(evalgate.touches(["brain/../docs/notes.md", None, 123]))  # type: ignore[list-item]

    def test_heldout_dir_ignores_whitespace_only_values(self) -> None:
        os.environ["EVAL_HELDOUT_DIR"] = "   "
        (self.root / "secrets" / "teeny.env").write_text(
            "SAFETY_JUDGE=0\nEVAL_HELDOUT_DIR=   \n",
            encoding="utf-8",
        )
        hand._ENV_CACHE = None
        self.assertEqual(evalgate.heldout_dir(), self.root / "secrets" / "heldout")

    def test_regressed_handles_none_and_judge_tuple_or_audit_dict_findings(self) -> None:
        self.assertFalse(evalgate.regressed(None))  # type: ignore[arg-type]
        self.assertFalse(evalgate.regressed({"findings": None}))
        self.assertTrue(evalgate.regressed({"findings": [{"rule": "eval_regressed"}]}))
        self.assertTrue(
            evalgate.regressed({"findings": [("eval_regressed", "fail", "eval", "regressed")]})
        )
        self.assertFalse(
            evalgate.regressed({"findings": [("eval_passed", "note", "eval", "ok")]})
        )


if __name__ == "__main__":
    unittest.main()
