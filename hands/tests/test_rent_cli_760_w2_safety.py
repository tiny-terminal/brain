"""Safety and boundary regression tests for hands/lib/teeny_hands/rent/cli.py."""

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

from teeny_hands.rent import actions, cli


class RentCliSafetyTest(unittest.TestCase):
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

    def test_id_bounds_reject_sqlite_overflow_non_positive_non_ascii_and_huge_ints(self) -> None:
        parse_id = cli._bounded(1, cli.MAX_SQLITE_ID, "ID")
        self.assertEqual(parse_id("1"), 1)
        self.assertEqual(parse_id(str(2**63 - 1)), 2**63 - 1)

        for bad in ("0", "-1", str(2**63), "\u0661\u0662", "1_2", "+12", " 12", "12\n", "9" * 5000, "", "abc", None):
            with self.subTest(bad=repr(bad)):
                with self.assertRaises(argparse.ArgumentTypeError):
                    parse_id(bad)  # type: ignore[arg-type]

    def test_get_resolve_and_cancel_reject_overflow_and_non_ascii_ids_before_sqlite(self) -> None:
        for verb_argv in (
            ["get", str(2**63)],
            ["get", "0"],
            ["get", "-5"],
            ["get", "\u0665"],
            ["resolve", str(2**63), "--as", "paid"],
            ["cancel", "1_0"],
        ):
            with self.subTest(argv=verb_argv), mock.patch.object(actions, "get") as m_get, \
                    mock.patch.object(actions, "resolve") as m_resolve, \
                    mock.patch.object(actions, "cancel") as m_cancel:
                code, payload = self._run_main(verb_argv)
                self.assertEqual(code, 1)
                self.assertEqual(payload, {"ok": False, "error": "bad arguments to hands/rent"})
                m_get.assert_not_called()
                m_resolve.assert_not_called()
                m_cancel.assert_not_called()

    def test_humans_validates_limit_and_filter_strings(self) -> None:
        with mock.patch.object(actions, "humans", return_value={"humans": []}) as m_humans:
            code, payload = self._run_main(
                ["humans", "--skill", " photography ", "--city", "London", "--country", "GB", "--limit", "50"]
            )
            self.assertEqual((code, payload["ok"]), (0, True))
            m_humans.assert_called_once_with("photography", "London", "GB", 50)

            code, payload = self._run_main(
                ["humans", "--skill", " Übersetzung ", "--city", "München", "--country", "Deutschland", "--limit", "12"]
            )
            self.assertEqual((code, payload["ok"]), (0, True))
            m_humans.assert_called_with("Übersetzung", "München", "Deutschland", 12)

        for bad_argv in (
            ["humans", "--limit", "\u0661\u0660"],
            ["humans", "--limit", "1_0"],
            ["humans", "--limit", "0"],
            ["humans", "--limit", "51"],
            ["humans", "--city", "   "],
            ["humans", "--skill", "photo\x00graphy"],
            ["humans", "--city", "London\n"],
            ["humans", "--country", "US\x85"],
            ["humans", "--skill", "x" * 121],
        ):
            with self.subTest(argv=bad_argv), mock.patch.object(actions, "humans") as m_humans:
                code, payload = self._run_main(bad_argv)
                self.assertEqual((code, payload["ok"]), (1, False))
                m_humans.assert_not_called()

    def test_main_rejects_lone_surrogates_and_malformed_argv_under_strict_utf8_stderr(self) -> None:
        for bad_argv in (["\udcff"], ["humans", "--city", "\ud800"], ["get", "\udc80"], [None], "status"):
            with self.subTest(argv=repr(bad_argv)):
                code, payload = self._run_main(bad_argv, strict_stderr=True)
                self.assertEqual(code, 1)
                self.assertEqual(payload, {"ok": False, "error": "bad arguments to hands/rent"})


if __name__ == "__main__":
    unittest.main()
