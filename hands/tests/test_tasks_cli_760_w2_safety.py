"""Safety and boundary regression tests for hands/lib/teeny_hands/tasks/cli.py."""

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

from teeny_hands.tasks import cli, queue


class TasksCliSafetyTest(unittest.TestCase):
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

    def test_limit_and_resolve_id_enforce_64_bit_canonical_ascii_bounds(self) -> None:
        self.assertEqual(cli._limit("1"), 1)
        self.assertEqual(cli._limit("500"), 500)
        parse_id = cli._bounded(1, cli.MAX_SQLITE_ID, "ID")
        self.assertEqual(parse_id(str(2**63 - 1)), 2**63 - 1)

        for bad in ("0", "-1", "\u0665\u0660", "5_0", "+50", " 50", "50\n", "9" * 5000, "", "abc", None):
            with self.subTest(bad=repr(bad)[:40]):
                with self.assertRaises(argparse.ArgumentTypeError):
                    cli._limit(bad)  # type: ignore[arg-type]
                with self.assertRaises(argparse.ArgumentTypeError):
                    parse_id(bad)  # type: ignore[arg-type]

        with self.assertRaises(argparse.ArgumentTypeError):
            parse_id(str(2**63))

    def test_resolve_and_add_block_sqlite_overflow_and_control_characters(self) -> None:
        with mock.patch.object(queue, "resolve", return_value={"task_id": 7, "status": "ok"}) as m_res:
            for bad_argv in (
                ["resolve", str(2**63), "--by-person", "--note", "done"],
                ["resolve", "0", "--by-person", "--note", "done"],
                ["resolve", "\u0667", "--by-person", "--note", "done"],
                ["resolve", "7", "--by-person", "--note", "bad\x00note"],
                ["resolve", "7", "--by-person", "--note", "bad\x85note"],
            ):
                with self.subTest(argv=bad_argv):
                    code, payload = self._run_main(bad_argv)
                    self.assertEqual((code, payload["ok"]), (1, False))
                    m_res.assert_not_called()

            code, payload = self._run_main(["resolve", "7", "--by-person", "--note", "settled cleanly"])
            self.assertEqual((code, payload["ok"]), (0, True))
            m_res.assert_called_once_with(7, "settled cleanly", failed=False)

        with mock.patch.object(queue, "add", return_value={"task_id": 1, "status": "pending"}) as m_add, \
                mock.patch("teeny_hands.hand.read_body", return_value={"goal": "g"}):
            for bad_src in ("   ", "playbook\nname", "playbook\x00name", "x" * 65):
                with self.subTest(source=repr(bad_src)):
                    code, payload = self._run_main(["add", "--source", bad_src])
                    self.assertEqual((code, payload["ok"]), (1, False))
                    m_add.assert_not_called()

            code, payload = self._run_main(["add", "--source", " playbook:demo "])
            self.assertEqual((code, payload["ok"]), (0, True))
            m_add.assert_called_once_with({"goal": "g"}, source="playbook:demo")

    def test_main_rejects_lone_surrogates_and_malformed_argv_under_strict_utf8_stderr(self) -> None:
        for bad_argv in (["\udcff"], ["list", "--limit", "\ud800"], [None], "next"):
            with self.subTest(argv=repr(bad_argv)):
                code, payload = self._run_main(bad_argv, strict_stderr=True)
                self.assertEqual(code, 1)
                self.assertEqual(payload, {"ok": False, "error": "bad arguments to hands/tasks"})


if __name__ == "__main__":
    unittest.main()
