"""Safety regression tests for hands/lib/teeny_hands/world/cli.py."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import unittest
from unittest import mock

from teeny_hands.world import cli, collect


class WorldCli761SafetyTest(unittest.TestCase):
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

    def test_days_enforces_canonical_ascii_bounds_and_handles_huge_digits(self) -> None:
        self.assertEqual(cli._days("1"), 1)
        self.assertEqual(cli._days("365"), 365)
        for bad in ("", "0", "366", "-7", "+7", "07", "007", " 7", "7\n", "3_0", "\u0667", "9" * 5000, None):
            with self.subTest(bad=repr(bad)[:30]):
                with self.assertRaisesRegex(argparse.ArgumentTypeError, r"^--days is 1\.\.365$"):
                    cli._days(bad)  # type: ignore[arg-type]

    def test_main_dispatches_valid_verbs_and_rejects_malformed_or_surrogate_argv(self) -> None:
        with mock.patch.object(collect, "report", return_value={"w": 1.0}) as m_rep,                 mock.patch.object(collect, "history", return_value={"rows": []}) as m_hist:
            code, payload = self._run_main(["report", "--days", "30"])
            self.assertEqual((code, payload["ok"], payload["w"]), (0, True, 1.0))
            m_rep.assert_called_once_with(30)

            code, payload = self._run_main(("history", "--days", "365"))
            self.assertEqual((code, payload["ok"]), (0, True))
            m_hist.assert_called_once_with(365)

            for bad_days in ("07", "\u0667", "9" * 5000):
                code, payload = self._run_main(["report", "--days", bad_days])
                self.assertEqual((code, payload["ok"], payload["error"]), (1, False, "bad arguments to hands/world"))
            self.assertEqual(m_rep.call_count, 1)

        for bad_argv in (["\ud800"], ["history", "--days", "\udcff"], [123], "snapshot"):
            with self.subTest(argv=repr(bad_argv)):
                code, payload = self._run_main(bad_argv, strict_stderr=True)
                self.assertEqual((code, payload), (1, {"ok": False, "error": "bad arguments to hands/world"}))


if __name__ == "__main__":
    unittest.main()
