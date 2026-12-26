"""Safety regression tests for hands/lib/teeny_hands/build/cli.py."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import unittest
from unittest import mock

from teeny_hands.build import cli, ledger


class BuildCli761SafetyTest(unittest.TestCase):
    def _run_main(self, argv: object, strict_stderr: bool = False) -> tuple[int, dict]:
        out = io.StringIO()
        raw_err = io.BytesIO()
        err = io.TextIOWrapper(raw_err, encoding="utf-8", errors="strict") if strict_stderr else io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(argv)  # type: ignore[arg-type]
        if strict_stderr:
            err.flush()
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        return code, json.loads(lines[0])

    def test_limit_enforces_canonical_ascii_bounds_and_handles_over_4300_digits(self) -> None:
        self.assertEqual(cli._limit("1"), 1)
        self.assertEqual(cli._limit("500"), 500)
        for bad in ("", "0", "501", "-1", "+10", "050", "01", " 10", "10\n", "1_0", "\u0665\u0660", "9" * 5000, None):
            with self.subTest(bad=repr(bad)[:30]):
                with self.assertRaisesRegex(argparse.ArgumentTypeError, r"^--limit is 1\.\.500$"):
                    cli._limit(bad)  # type: ignore[arg-type]

    def test_main_dispatches_jobs_and_rejects_malformed_or_surrogate_argv(self) -> None:
        with mock.patch.object(ledger, "listing", return_value={"jobs": []}) as m_list:
            code, payload = self._run_main(["jobs", "--limit", "500"])
            self.assertEqual((code, payload["ok"], payload["jobs"]), (0, True, []))
            m_list.assert_called_once_with(None, 500)

            for bad_lim in ("050", "\u0665", "9" * 5000):
                code, payload = self._run_main(["jobs", "--limit", bad_lim])
                self.assertEqual((code, payload["ok"], payload["error"]), (1, False, "bad arguments to hands/build"))
            self.assertEqual(m_list.call_count, 1)

        for bad_argv in (["\ud800"], ["jobs", "--limit", "\udcff"], [None], "frozen"):
            with self.subTest(argv=repr(bad_argv)):
                code, payload = self._run_main(bad_argv, strict_stderr=True)
                self.assertEqual((code, payload), (1, {"ok": False, "error": "bad arguments to hands/build"}))


if __name__ == "__main__":
    unittest.main()
