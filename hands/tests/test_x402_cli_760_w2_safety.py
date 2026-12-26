"""Safety and boundary regression tests for hands/lib/teeny_hands/x402/cli.py."""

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

from teeny_hands.x402 import cli, fund, search


class X402CliSafetyTest(unittest.TestCase):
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

    def test_bounded_and_ascii_int_enforce_canonical_ascii_and_reject_5000_digit_values(self) -> None:
        parse_max = cli._bounded(1, 500, "--max")
        self.assertEqual(parse_max("1"), 1)
        self.assertEqual(parse_max("500"), 500)

        parse_n = cli._ascii_int("--n")
        self.assertEqual(parse_n("11"), 11)
        self.assertEqual(parse_n("-1"), -1)
        self.assertEqual(parse_n("0"), 0)

        for bad in ("\u0665", "1_0", "+5", " 5", "5\n", "-0", "", "abc", "9" * 5000, None, True):
            with self.subTest(bad=repr(bad)[:40]):
                with self.assertRaises(argparse.ArgumentTypeError):
                    parse_max(bad)  # type: ignore[arg-type]
                with self.assertRaises(argparse.ArgumentTypeError):
                    parse_n(bad)  # type: ignore[arg-type]

    def test_search_crawl_and_contents_refuse_control_characters_and_whitespace_urls(self) -> None:
        with mock.patch.object(search, "search", return_value={"results": []}) as m_search, \
                mock.patch.object(search, "crawl", return_value={"results": []}) as m_crawl, \
                mock.patch.object(search, "contents", return_value={"results": []}) as m_contents:
            code, payload = self._run_main(["search", "agent\x00query"])
            self.assertEqual((code, payload["rule"]), (2, "query"))
            m_search.assert_not_called()

            code, payload = self._run_main(["crawl", "line1\nline2"])
            self.assertEqual((code, payload["rule"]), (2, "query"))
            m_crawl.assert_not_called()

            for bad_url in ("https://example.com/a b", "https://example.com/a\x00b", "https://example.com/a\x85b"):
                with self.subTest(url=repr(bad_url)):
                    code, payload = self._run_main(["contents", bad_url])
                    self.assertEqual((code, payload["rule"]), (2, "urls"))
                    m_contents.assert_not_called()

            self.assertEqual(self._run_main(["search", "q", "--n", "\u0665"])[0], 1)
            m_search.assert_not_called()

            self.assertEqual(self._run_main(["search", "openhuman agent", "--n", "3"])[0], 0)
            m_search.assert_called_once_with("openhuman agent", 3, "auto", "text")

            self.assertEqual(self._run_main(["contents", "https://example.com/a"])[0], 0)
            m_contents.assert_called_once_with(["https://example.com/a"])

        with mock.patch.object(fund, "log", return_value={"requests": [], "fund_runs": []}) as m_log:
            self.assertEqual(self._run_main(["log", "--max", "25"])[0], 0)
            m_log.assert_called_once_with(25)

    def test_main_rejects_lone_surrogates_and_malformed_argv_under_strict_utf8_stderr(self) -> None:
        for bad_argv in (["\udcff"], ["search", "\ud800"], ["log", "--max", "\udc80"], [None], "fund"):
            with self.subTest(argv=repr(bad_argv)):
                code, payload = self._run_main(bad_argv, strict_stderr=True)
                self.assertEqual(code, 1)
                self.assertEqual(payload, {"ok": False, "error": "bad arguments to hands/x402"})


if __name__ == "__main__":
    unittest.main()
