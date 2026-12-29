"""Safety regression tests for hands/lib/teeny_hands/lore/cli.py."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import unittest
from unittest import mock

from teeny_hands.lore import cli, events


class LoreCli761SafetyTest(unittest.TestCase):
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

    def test_days_enforces_canonical_ascii_bounds_and_handles_over_4300_digits(self) -> None:
        self.assertEqual(cli._days("1"), 1)
        self.assertEqual(cli._days("14"), 14)
        for bad in ("", "0", "15", "-1", "+5", "05", "001", " 5", "5\n", "1_0", "\u0665", "9" * 5000, None):
            with self.subTest(bad=repr(bad)[:30]):
                with self.assertRaisesRegex(argparse.ArgumentTypeError, r"^--days is 1\.\.14$"):
                    cli._days(bad)  # type: ignore[arg-type]

    def test_main_dispatches_valid_days_and_rejects_malformed_or_surrogate_argv(self) -> None:
        with mock.patch.object(events, "recent", return_value={"events": []}) as m_recent:
            code, payload = self._run_main(["events", "--days", "14"])
            self.assertEqual((code, payload["ok"]), (0, True))
            m_recent.assert_called_once_with(14)

            for bad_days in ("05", "\u0665", "9" * 5000):
                code, payload = self._run_main(["events", "--days", bad_days])
                self.assertEqual((code, payload["ok"], payload["error"]), (1, False, "bad arguments to hands/lore"))
            self.assertEqual(m_recent.call_count, 1)

        for bad_argv in (["\ud800"], ["events", "--days", "\udcff"], [None], "events"):
            with self.subTest(argv=repr(bad_argv)):
                code, payload = self._run_main(bad_argv, strict_stderr=True)
                self.assertEqual((code, payload), (1, {"ok": False, "error": "bad arguments to hands/lore"}))


if __name__ == "__main__":
    unittest.main()
