"""Safety and boundary regression tests for hands/lib/teeny_hands/slopcash/cli.py."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from teeny_hands import hand
from teeny_hands.slopcash import actions, cli, reads


class SlopcashCliSafetyTest(unittest.TestCase):
    def _run_main(self, argv: object, strict_stderr: bool = False) -> tuple[int, dict]:
        out = io.StringIO()
        raw_err = io.BytesIO()
        err = io.TextIOWrapper(raw_err, encoding="utf-8", errors="strict") if strict_stderr else io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(argv)  # type: ignore[arg-type]
        if strict_stderr:
            err.flush()
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 1, f"expected one JSON line, got {out.getvalue()!r}")
        return code, json.loads(lines[0])

    def test_bounded_enforces_canonical_ascii_and_rejects_huge_or_non_string_values(self) -> None:
        parse_max = cli._bounded(1, 100, "--max")
        self.assertEqual(parse_max("1"), 1)
        self.assertEqual(parse_max("100"), 100)

        for bad in ("\u0662\u0660", "2_0", "+20", " 20", "20\n", "0", "101", "-1", "", "abc", "9" * 5000, None, True):
            with self.subTest(bad=repr(bad)):
                with self.assertRaises(argparse.ArgumentTypeError):
                    parse_max(bad)  # type: ignore[arg-type]

        with self.assertRaises(argparse.ArgumentTypeError):
            cli._bounded(-5, 5, "offset")("-0")

    def test_steward_and_repo_reject_trailing_newline_bypass_and_dot_segments(self) -> None:
        self.assertIsNone(cli._steward(None))
        self.assertEqual(cli._steward("@teenydroid"), "@teenydroid")
        self.assertEqual(cli._steward("teeny-droid"), "teeny-droid")

        for bad_steward in ("teenydroid\n", "@teenydroid\n", "-teeny", "", "a" * 40, "teeny/droid"):
            with self.subTest(steward=repr(bad_steward)):
                with self.assertRaises(hand.HandError):
                    cli._steward(bad_steward)

        self.assertIsNone(cli._repo(None))
        self.assertEqual(cli._repo("tiny-terminal/brain"), "tiny-terminal/brain")

        for bad_repo in ("tiny-terminal/brain\n", "tiny-terminal/.", "tiny-terminal/..", "tiny-terminal", "owner/a b"):
            with self.subTest(repo=repr(bad_repo)):
                with self.assertRaises(hand.HandError):
                    cli._repo(bad_repo)

    def test_main_blocks_trailing_newlines_and_control_chars_before_downstream_calls(self) -> None:
        with mock.patch.object(reads, "jobs", return_value={"steward": "teenydroid", "jobs": []}) as m_jobs:
            code, payload = self._run_main(["jobs", "--steward", "teenydroid\n"])
            self.assertEqual((code, payload["ok"]), (1, False))
            m_jobs.assert_not_called()

            code, payload = self._run_main(["jobs", "--steward", "@teenydroid"])
            self.assertEqual((code, payload["ok"]), (0, True))
            m_jobs.assert_called_once_with("@teenydroid")

        with mock.patch.object(reads, "submission", return_value={"number": 42}) as m_sub:
            code, payload = self._run_main(["submission", "42", "--repo", "tiny-terminal/brain\n"])
            self.assertEqual((code, payload["ok"]), (1, False))
            m_sub.assert_not_called()

            code, payload = self._run_main(["submission", "\u0664\u0662"])
            self.assertEqual((code, payload["ok"]), (1, False))
            m_sub.assert_not_called()

            code, payload = self._run_main(["submission", "42", "--repo", "tiny-terminal/brain"])
            self.assertEqual((code, payload["ok"]), (0, True))
            m_sub.assert_called_once_with(42, "tiny-terminal/brain")

        with mock.patch.object(actions, "post_job", return_value={"preview": True}) as m_post:
            code, payload = self._run_main(["post-job", "--file", "edit.json", "--reason", "bad\x00reason"])
            self.assertEqual((code, payload["ok"]), (1, False))
            m_post.assert_not_called()

            code, payload = self._run_main(["post-job", "--file", "edit.json", "--reason", "bad\x85reason"])
            self.assertEqual((code, payload["ok"]), (1, False))
            m_post.assert_not_called()

            code, payload = self._run_main(["post-job", "--file", "edit.json", "--reason", "clean update"])
            self.assertEqual((code, payload["ok"]), (0, True))
            m_post.assert_called_once_with("edit.json", "clean update", False)

    def test_main_rejects_lone_surrogates_and_malformed_argv_under_strict_utf8_stderr(self) -> None:
        for bad_argv in (["\udcff"], ["project", "\ud800"], ["submissions", "--max", "\udc80"], [None], "setup"):
            with self.subTest(argv=repr(bad_argv)):
                code, payload = self._run_main(bad_argv, strict_stderr=True)
                self.assertEqual(code, 1)
                self.assertEqual(payload, {"ok": False, "error": "bad arguments to hands/slopcash"})


if __name__ == "__main__":
    unittest.main()
