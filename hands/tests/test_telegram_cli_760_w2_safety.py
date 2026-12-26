"""Safety and boundary regression tests for hands/lib/teeny_hands/telegram/cli.py."""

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

from teeny_hands.telegram import cli, client, inbox


class TelegramCliSafetyTest(unittest.TestCase):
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

    def test_bounded_enforces_canonical_ascii_bounds(self) -> None:
        parse_max = cli._bounded(1, 100)
        self.assertEqual(parse_max("1"), 1)
        self.assertEqual(parse_max("100"), 100)

        for bad in ("\u0661\u0660", "1_0", "+10", " 10", "10\n", "0", "101", "-1", "", "abc", "9" * 5000, None, True):
            with self.subTest(bad=repr(bad)[:40]):
                with self.assertRaises(argparse.ArgumentTypeError):
                    parse_max(bad)  # type: ignore[arg-type]

        with self.assertRaises(argparse.ArgumentTypeError):
            cli._bounded(-5, 5)("-0")

    def test_whoami_validates_getme_payload_and_rejects_bool_or_missing_id(self) -> None:
        fake_bot = mock.Mock()
        fake_bot.call.return_value = {
            "id": 999,
            "username": "teenydroid_bot",
            "first_name": "Teeny",
            "can_read_all_group_messages": True,
        }
        with mock.patch.object(client, "bot", return_value=fake_bot), \
                mock.patch.object(client, "owners", return_value={42, 7}):
            code, payload = self._run_main(["whoami"])
            self.assertEqual((code, payload["ok"], payload["id"], payload["owners"]), (0, True, 999, [7, 42]))

        for bad_me in (None, [], "bad", {}, {"id": None}, {"id": "999"}, {"id": True}):
            with self.subTest(me=repr(bad_me)):
                fake_bot.call.return_value = bad_me
                with mock.patch.object(client, "bot", return_value=fake_bot):
                    code, payload = self._run_main(["whoami"])
                    self.assertEqual(code, 1)
                    self.assertFalse(payload["ok"])
                    self.assertIn("unreadable", payload["error"])

    def test_ingest_and_surrogate_argv_handling(self) -> None:
        with mock.patch.object(inbox, "ingest", return_value={"new": {}}) as m_ing:
            self.assertEqual(self._run_main(["ingest", "--max", "\u0665\u0660"])[0], 1)
            m_ing.assert_not_called()

            code, payload = self._run_main(("ingest", "--max", "50"))
            self.assertEqual((code, payload["ok"]), (0, True))
            m_ing.assert_called_once_with(50)

        for bad_argv in (["\udcff"], ["ingest", "--max", "\ud800"], [None], "chats"):
            with self.subTest(argv=repr(bad_argv)):
                code, payload = self._run_main(bad_argv, strict_stderr=True)
                self.assertEqual(code, 1)
                self.assertEqual(payload, {"ok": False, "error": "bad arguments to hands/telegram"})


if __name__ == "__main__":
    unittest.main()
